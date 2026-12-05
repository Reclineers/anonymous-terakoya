# Experiment: vacuous truth in a migration check

A test that only asserts that all new-route cases pass can also pass when no new-route case ran. This standalone smoke test uses three synthetic inputs and no dependencies.

```js
const fixtures = [
  [{ route: 'new', ok: true }],
  [{ route: 'old', ok: true }],
  [{ route: 'new', ok: false }],
];
const result = fixtures.map(rows => {
  const cases = rows.filter(row => row.route === 'new');
  const allPass = cases.every(row => row.ok);
  return [cases.length, allPass, cases.length > 0 && allPass];
});
if (JSON.stringify(result) !== '[[1,true,true],[0,true,false],[1,false,false]]') {
  throw new Error('Unexpected result');
}
console.log(JSON.stringify(result));
```

Paste the snippet into a JavaScript runtime. Each row reports the number of new-route cases, the plain check, and the check with a coverage requirement. The missing route passes the plain check but fails the coverage requirement. This example does not execute or modify any application code.
