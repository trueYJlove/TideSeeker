import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';
import { JSDOM } from 'jsdom';

test('loadFile renderer contains its production policy before any resources', () => {
  const html = readFileSync(new URL('../out/renderer/index.html', import.meta.url), 'utf8');
  const { document, Node } = new JSDOM(html).window;
  const policies = document.head.querySelectorAll('meta[http-equiv="Content-Security-Policy"]');
  assert.equal(policies.length, 1);
  const meta = policies[0];
  const directives = new Map(meta.content.split(';').map((rule) => {
    const [key, ...values] = rule.trim().split(/\s+/);
    return [key, values];
  }));
  for (const name of ['default-src', 'script-src']) assert.deepEqual(directives.get(name), ["'self'"]);
  for (const name of ['connect-src', 'object-src', 'base-uri', 'form-action']) {
    assert.deepEqual(directives.get(name), ["'none'"]);
  }
  for (const resource of document.querySelectorAll('script, link[rel="stylesheet"]')) {
    assert.ok(meta.compareDocumentPosition(resource) & Node.DOCUMENT_POSITION_FOLLOWING);
  }
});
