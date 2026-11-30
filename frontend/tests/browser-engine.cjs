// Use the same interaction suites in Chromium and Safari's WebKit engine.
const playwright = require('playwright');
const engine = process.env.BROWSER_ENGINE || 'chromium';
if (!['chromium', 'webkit', 'firefox'].includes(engine)) {
  throw new Error(`Unknown BROWSER_ENGINE: ${engine}`);
}

exports.launchBrowser = (options = {}) => {
  const {args, ...common} = options;
  return playwright[engine].launch({
    ...(process.env.BROWSER_EXECUTABLE ? {executablePath: process.env.BROWSER_EXECUTABLE} : {}),
    ...common,
    ...(engine === 'chromium' ? {args} : {}),
  });
};
