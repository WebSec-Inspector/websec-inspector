import { startFixture } from './fixture-server.mjs';

const TOKEN_PATTERN = /^websec-verify-[A-Za-z0-9_-]+$/;
let fixture;

async function readHiddenToken() {
  if (!process.stdin.isTTY || typeof process.stdin.setRawMode !== 'function') {
    throw new Error('Run this helper in an interactive terminal so the token can stay hidden.');
  }

  process.stdout.write('Paste the verification token (input hidden): ');
  process.stdin.setRawMode(true);
  process.stdin.resume();

  try {
    return await new Promise((resolve, reject) => {
      let value = '';
      const onData = chunk => {
        for (const byte of chunk) {
          if (byte === 3) {
            process.stdin.off('data', onData);
            reject(new Error('Token entry canceled.'));
            return;
          }
          if (byte === 13 || byte === 10) {
            process.stdin.off('data', onData);
            resolve(value);
            return;
          }
          if (byte === 8 || byte === 127) {
            value = value.slice(0, -1);
            continue;
          }
          if (byte >= 32 && byte <= 126) value += String.fromCharCode(byte);
        }
      };
      process.stdin.on('data', onData);
    });
  } finally {
    process.stdin.setRawMode(false);
    process.stdin.pause();
    process.stdout.write('\n');
  }
}

try {
  fixture = await startFixture();
  console.log('Disposable proof fixture is running for the fixed local target https://host.docker.internal.');
  console.log('Create the scan in the WebSec Inspector UI, then paste its challenge here.');

  for (;;) {
    const token = (await readHiddenToken()).trim();
    if (TOKEN_PATTERN.test(token)) {
      fixture.setToken(token);
      break;
    }
    console.log('The challenge format was not recognized. Request a fresh challenge and try again.');
  }

  console.log('Proof published to the local fixture. Keep this terminal open while confirming it in the UI.');
  console.log('Press Ctrl+C here to close the fixture.');
  await new Promise(resolve => process.once('SIGINT', resolve));
} catch (error) {
  // Never print user input or page contents; only the error class is retained.
  console.error(`Demo fixture stopped (${error?.name || 'Error'}).`);
  process.exitCode = 1;
} finally {
  if (fixture) await fixture.close();
}
