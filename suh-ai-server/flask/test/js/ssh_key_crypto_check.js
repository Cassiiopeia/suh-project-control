/* ssh-key-crypto.js 점검 (node 로 실행, test_ssh_key_crypto_js.py 가 호출)
   키 만들기 > 비밀 키 파일 저장(600) > 결과 JSON (공개 키·지문·파일 경로) / 보관 왕복·틀린 키·변조 검사 */
const fs = require('fs');
const path = require('path');

require(path.join(__dirname, '..', '..', 'static', 'js', 'ssh-key-crypto.js'));
const sshKeyCrypto = globalThis.sshKeyCrypto;

async function expectDecryptFailure(vault, adminKey, fingerprint) {
  try {
    await sshKeyCrypto.decryptFromVault(vault, adminKey, fingerprint);
    return false;
  } catch (error) {
    return error instanceof sshKeyCrypto.VaultDecryptError;
  }
}

async function main() {
  const outputDirectory = process.argv[2];
  // 시험용 관리자 키: 실행마다 무작위 (고정 값 없음)
  const adminKey = Buffer.from(crypto.getRandomValues(new Uint8Array(24))).toString('hex');
  const otherAdminKey = adminKey + 'x';
  const generated = await sshKeyCrypto.generateEd25519KeyPair('ssh-key-crypto-check');
  const privateKeyPath = path.join(outputDirectory, 'id_ed25519_check');
  fs.writeFileSync(privateKeyPath, generated.privateKeyText, { mode: 0o600 });

  const vault = await sshKeyCrypto.encryptForVault(generated.privateKeyText, adminKey, generated.fingerprint);
  const roundTrip = await sshKeyCrypto.decryptFromVault(vault, adminKey, generated.fingerprint);
  const tamperedBytes = Buffer.from(vault.ciphertext, 'base64');
  tamperedBytes[0] ^= 0x01;
  const tampered = Object.assign({}, vault, { ciphertext: tamperedBytes.toString('base64') });

  console.log(JSON.stringify({
    publicKeyLine: generated.publicKeyLine,
    fingerprint: generated.fingerprint,
    privateKeyPath: privateKeyPath,
    vaultIterations: vault.kdf_iterations,
    isRoundTripEqual: roundTrip === generated.privateKeyText,
    isWrongKeyRejected: await expectDecryptFailure(vault, otherAdminKey, generated.fingerprint),
    isTamperRejected: await expectDecryptFailure(tampered, adminKey, generated.fingerprint),
    isOtherFingerprintRejected: await expectDecryptFailure(vault, adminKey, 'SHA256:other'),
    hasPlaintextInVault: Buffer.from(vault.ciphertext, 'base64').toString('latin1').includes('PRIVATE KEY'),
  }));
}

main().catch(function (error) { console.error(error && error.message); process.exit(1); });
