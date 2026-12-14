/* gbrain-token-result.js 복사 대체 경로 점검 (#235, node 로 실행, test_gbrain_copy_fallback_js.py 가 호출)
   가짜 DOM 위에서 상황별로 copyFieldValue 를 불러 결과·토스트·칸 선택·콘솔 기록을 JSON 으로 출력 */
const path = require('path');

const SECRET_VALUE = 'gbrain-check-secret-value';

function createField() {
  return {
    value: SECRET_VALUE,
    isFocused: false,
    isSelected: false,
    focus() { this.isFocused = true; },
    select() { this.isSelected = true; },
    setSelectionRange(start, end) { this.isSelected = start === 0 && end === this.value.length; },
    addEventListener() {},
  };
}

const state = { field: createField(), toasts: [], consoleLines: [], execCommandCalls: 0 };

globalThis.window = globalThis;
globalThis.gbrainPage = { getElement: function () { return state.field; } };
globalThis.showToast = function (message, type) { state.toasts.push({ message: message, type: type }); };
globalThis.document = {
  addEventListener() {},
  querySelectorAll() { return []; },
  execCommand() { return false; },
};
const originalWarn = console.warn;
console.warn = function () { state.consoleLines.push(Array.from(arguments).join(' ')); };

function setClipboard(clipboard, isSecureContext) {
  Object.defineProperty(globalThis, 'navigator', { value: { clipboard: clipboard }, configurable: true, writable: true });
  globalThis.isSecureContext = isSecureContext;
}

require(path.join(__dirname, '..', '..', 'static', 'js', 'gbrain-token-result.js'));
const copyFieldValue = globalThis.gbrainTokenResult.copyFieldValue;

async function runCase(options) {
  state.field = createField();
  state.toasts = [];
  state.execCommandCalls = 0;
  setClipboard(options.clipboard, options.isSecureContext);
  document.execCommand = function (command) {
    state.execCommandCalls += 1;
    if (command !== 'copy') return false;
    return options.execCommand();
  };
  const method = await copyFieldValue('token-secret-value');
  return {
    method: method,
    toastTypes: state.toasts.map(function (toast) { return toast.type; }),
    toastMessages: state.toasts.map(function (toast) { return toast.message; }),
    isFieldSelected: state.field.isSelected,
    isFieldFocused: state.field.isFocused,
    execCommandCalls: state.execCommandCalls,
  };
}

const allowedClipboard = { writeText: function () { return Promise.resolve(); } };
const rejectedClipboard = { writeText: function () { return Promise.reject(new Error('NotAllowedError: Document is not focused')); } };

async function main() {
  const result = {
    clipboardAllowed: await runCase({ clipboard: allowedClipboard, isSecureContext: true, execCommand: () => true }),
    clipboardRejectedSelectionWorks: await runCase({ clipboard: rejectedClipboard, isSecureContext: true, execCommand: () => true }),
    clipboardRejectedSelectionFails: await runCase({ clipboard: rejectedClipboard, isSecureContext: true, execCommand: () => false }),
    noClipboardSelectionThrows: await runCase({ clipboard: undefined, isSecureContext: false, execCommand: () => { throw new Error('unsupported'); } }),
  };
  result.hasSecretInConsole = state.consoleLines.some(function (line) { return line.includes(SECRET_VALUE); });
  console.warn = originalWarn;
  console.log(JSON.stringify(result));
}

main().catch(function (error) { console.error(error && error.message); process.exit(1); });
