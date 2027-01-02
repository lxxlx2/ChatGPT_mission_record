// Emit a case receipt only after checking a result from the running page.
const assert = require('node:assert/strict');
module.exports = function prove(name, observed, expected) {
  assert.deepEqual(observed, expected, name);
  console.log('FRANK_CASE ' + name + ' asserted');
};
