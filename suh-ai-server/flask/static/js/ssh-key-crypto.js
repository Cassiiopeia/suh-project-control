/* SSH 키 브라우저 암호 기능 (#238): ed25519 키 쌍 만들기, OpenSSH 비밀 키 파일 만들기, 보관 암호화·복호화
   WebCrypto 만 사용 (외부 라이브러리·CDN 없음), 비밀 키 원문은 이 파일 밖으로 보내지 않음
   보관: PBKDF2-SHA256 60만 회(관리자 키) > AES-256-GCM, 키마다 salt·iv 새로, AAD = 지문 */
(function (root) {
  const subtle = root.crypto.subtle;
  const KEY_TYPE_ED25519 = 'ssh-ed25519';
  const OPENSSH_MAGIC = 'openssh-key-v1\0';
  const OPENSSH_BLOCK_BYTES = 8;  // 암호 없음(none) 블록 크기
  const PEM_LINE_LENGTH = 70;     // ssh-keygen 과 같은 줄 길이
  const VAULT = {
    formatVersion: 1, kdf: 'PBKDF2-SHA256', iterations: 600000, cipher: 'AES-256-GCM',
    saltBytes: 16, ivBytes: 12, aadPrefix: 'ssh-key-vault|v1|',
  };

  // 바이트 도구 (SSH wire 형식: uint32 길이 + 바이트)
  const textEncoder = new TextEncoder();
  function utf8(text) { return textEncoder.encode(text); }
  function concatBytes(parts) {
    const total = parts.reduce(function (sum, part) { return sum + part.length; }, 0);
    const joined = new Uint8Array(total);
    let offset = 0;
    parts.forEach(function (part) { joined.set(part, offset); offset += part.length; });
    return joined;
  }
  function uint32(value) {
    const bytes = new Uint8Array(4);
    new DataView(bytes.buffer).setUint32(0, value >>> 0);
    return bytes;
  }
  function sshString(bytes) {
    const data = typeof bytes === 'string' ? utf8(bytes) : bytes;
    return concatBytes([uint32(data.length), data]);
  }
  function toBase64(bytes) {
    let binary = '';
    for (let index = 0; index < bytes.length; index += 1) binary += String.fromCharCode(bytes[index]);
    return root.btoa(binary);
  }
  function fromBase64(text) {
    const binary = root.atob(text);
    const bytes = new Uint8Array(binary.length);
    for (let index = 0; index < binary.length; index += 1) bytes[index] = binary.charCodeAt(index);
    return bytes;
  }
  function fromBase64Url(text) {
    const padded = text.replace(/-/g, '+').replace(/_/g, '/') + '==='.slice((text.length + 3) % 4);
    return fromBase64(padded);
  }
  function randomBytes(length) { return root.crypto.getRandomValues(new Uint8Array(length)); }

  // 공개 키 blob > 지문 (ssh-keygen -l 과 같은 모양)
  async function computeFingerprint(publicKeyBlob) {
    const digest = new Uint8Array(await subtle.digest('SHA-256', publicKeyBlob));
    return 'SHA256:' + toBase64(digest).replace(/=+$/, '');
  }

  // 이 브라우저가 WebCrypto Ed25519 를 지원하는지
  async function isEd25519Supported() {
    try {
      await subtle.generateKey({ name: 'Ed25519' }, true, ['sign', 'verify']);
      return true;
    } catch (error) {
      return false;
    }
  }

  // OpenSSH 비밀 키 파일 (암호 없음): 매직 > none/none > 공개 키 > 비밀 부분(검사값 2개·키·주석·패딩)
  function buildOpenSshPrivateKey(seed, publicKey, publicKeyBlob, comment) {
    const checkValue = new DataView(randomBytes(4).buffer).getUint32(0);
    const secretPair = concatBytes([seed, publicKey]);
    const privateParts = [uint32(checkValue), uint32(checkValue), sshString(KEY_TYPE_ED25519),
      sshString(publicKey), sshString(secretPair), sshString(comment)];
    let privateSection = concatBytes(privateParts);
    const padding = [];
    for (let padValue = 1; (privateSection.length + padding.length) % OPENSSH_BLOCK_BYTES !== 0; padValue += 1) {
      padding.push(padValue & 0xff);
    }
    privateSection = concatBytes([privateSection, new Uint8Array(padding)]);
    const body = concatBytes([utf8(OPENSSH_MAGIC), sshString('none'), sshString('none'), sshString(new Uint8Array(0)),
      uint32(1), sshString(publicKeyBlob), sshString(privateSection)]);
    const base64Body = toBase64(body);
    const wrapped = base64Body.match(new RegExp('.{1,' + PEM_LINE_LENGTH + '}', 'g')).join('\n');
    // 원문이 든 임시 배열 지우기 (문자열은 GC 에 맡김)
    secretPair.fill(0);
    privateSection.fill(0);
    body.fill(0);
    return '-----BEGIN OPENSSH PRIVATE KEY-----\n' + wrapped + '\n-----END OPENSSH PRIVATE KEY-----\n';
  }

  // ed25519 키 쌍 만들기 > 공개 키 한 줄, 비밀 키 파일 내용, 지문
  async function generateEd25519KeyPair(comment) {
    const keyPair = await subtle.generateKey({ name: 'Ed25519' }, true, ['sign', 'verify']);
    const jwk = await subtle.exportKey('jwk', keyPair.privateKey);
    const seed = fromBase64Url(jwk.d);
    const publicKey = fromBase64Url(jwk.x);
    const publicKeyBlob = concatBytes([sshString(KEY_TYPE_ED25519), sshString(publicKey)]);
    const publicKeyLine = KEY_TYPE_ED25519 + ' ' + toBase64(publicKeyBlob) + (comment ? ' ' + comment : '');
    const privateKeyText = buildOpenSshPrivateKey(seed, publicKey, publicKeyBlob, comment || '');
    const fingerprint = await computeFingerprint(publicKeyBlob);
    seed.fill(0);
    jwk.d = '';
    return { publicKeyLine: publicKeyLine, privateKeyText: privateKeyText, fingerprint: fingerprint };
  }

  // 관리자 키 > AES-256-GCM 키 (PBKDF2-SHA256)
  async function deriveVaultKey(adminKey, salt, iterations) {
    const baseKey = await subtle.importKey('raw', utf8(adminKey), 'PBKDF2', false, ['deriveKey']);
    return subtle.deriveKey({ name: 'PBKDF2', hash: 'SHA-256', salt: salt, iterations: iterations },
      baseKey, { name: 'AES-GCM', length: 256 }, false, ['encrypt', 'decrypt']);
  }

  // 비밀 키 파일 내용 > 보관 암호문 (서버 저장 형식)
  async function encryptForVault(privateKeyText, adminKey, fingerprint) {
    if (!adminKey) throw new Error('admin key required');
    const salt = randomBytes(VAULT.saltBytes);
    const iv = randomBytes(VAULT.ivBytes);
    const aesKey = await deriveVaultKey(adminKey, salt, VAULT.iterations);
    const plaintext = utf8(privateKeyText);
    const ciphertext = new Uint8Array(await subtle.encrypt(
      { name: 'AES-GCM', iv: iv, additionalData: utf8(VAULT.aadPrefix + fingerprint) }, aesKey, plaintext));
    plaintext.fill(0);
    return {
      format_version: VAULT.formatVersion, kdf: VAULT.kdf, kdf_iterations: VAULT.iterations, cipher: VAULT.cipher,
      salt: toBase64(salt), iv: toBase64(iv), ciphertext: toBase64(ciphertext),
    };
  }

  // 보관 암호문 > 비밀 키 파일 내용 (관리자 키가 다르거나 변조되면 VaultDecryptError)
  async function decryptFromVault(vault, adminKey, fingerprint) {
    const isKnownScheme = vault && vault.format_version === VAULT.formatVersion && vault.kdf === VAULT.kdf &&
      vault.cipher === VAULT.cipher;
    if (!isKnownScheme) throw new VaultDecryptError('unknown vault format');
    try {
      const aesKey = await deriveVaultKey(adminKey, fromBase64(vault.salt), vault.kdf_iterations);
      const plaintext = await subtle.decrypt(
        { name: 'AES-GCM', iv: fromBase64(vault.iv), additionalData: utf8(VAULT.aadPrefix + fingerprint) },
        aesKey, fromBase64(vault.ciphertext));
      return new TextDecoder().decode(plaintext);
    } catch (error) {
      throw new VaultDecryptError('decrypt failed');
    }
  }

  class VaultDecryptError extends Error {}

  root.sshKeyCrypto = {
    isEd25519Supported: isEd25519Supported,
    generateEd25519KeyPair: generateEd25519KeyPair,
    encryptForVault: encryptForVault,
    decryptFromVault: decryptFromVault,
    VaultDecryptError: VaultDecryptError,
    VAULT_KDF_ITERATIONS: VAULT.iterations,
  };
})(typeof window !== 'undefined' ? window : globalThis);
