'use strict';
const assert=require('node:assert/strict');
const plan=require('./plan');
const run=(update={})=>plan({n:'230',p:'26',k:'230',form:'P',review:true,stock:'0',...update});
assert.deepEqual(run().kg,[53.8,92.7,52.9]);
assert.deepEqual(run().bags,[2,3,2]);
assert.equal(run().cost,6499.5);
const five=run({stock:'5'});
assert.deepEqual(five.bags,[1,3,2]);
assert.deepEqual(five.kg,run().kg);
assert.equal(five.cost,5149.5);
assert.equal(five.avoided,1350);
assert.equal(run({stock:'53.8'}).bags[0],0);
assert.equal(run({stock:'3.7'}).bags[0],2);
assert.equal(run({stock:'3.8'}).bags[0],1);
assert.equal(run({p:'47.5',form:'P2O5'}).kg[0],59.8);
for (const [update,reason] of [[{form:''},'form'],[{review:false},'review'],[{k:''},'k'],[{p:'47.5'},'range'],[{n:'280.1'},'range'],[{p:'-26'},'p'],[{stock:'-1'},'stock'],[{stock:'NaN'},'stock'],[{k:'0'},'range'],[{n:'2e2'},'n']]) {
  const result=run(update);
  assert.equal(result.error,reason);
  assert.equal(result.cost,undefined);
}
console.log('PASS: 12 purchase and quantity checks, 10 refusal cases');
