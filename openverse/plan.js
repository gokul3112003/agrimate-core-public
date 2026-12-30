/* AgriMate • single demonstration profile. cf. ml/app/soil/{profiles,dose,normalize}.py */
'use strict';
function plan(input){
  const {form,stock}=input;
  const valid=v=>typeof v==='string'&&/^\d{1,4}(\.\d{1,3})?$/.test(v);
  if(!form||!['P','P2O5'].includes(form))return {error:'form'};
  for(const k of ['n','p','k','stock'])if(!valid(input[k]))return {error:k};
  const n=+input.n,p=+input.p*(form==='P'?1:.4364),k=+input.k;
  const r=v=>Math.round((v+1e-10)*10)/10;
  const N=r(196-.29*n),P=r(Math.max(25,94.5-1.28*p)),K=r(175-.42*k);
  const dap=P/.46;
  const kg=[dap,Math.max(0,N-dap*.18)/.46,K/.6].map(v=>r(v*.404686));
  const outside=n<180||n>280?'n':p<16||p>36?'p':k<180||k>280?'k':null;
  if(outside)return {error:'range',field:outside};
  if(!input.review)return {error:'review'};
  const bags=kg.map((v,i)=>Math.ceil(Math.max(0,v-(i?0:Number(stock)))/[50,45,50][i]));
  const cost=bags[0]*1350+bags[1]*266.5+bags[2]*1500;
  return {kg,bags,cost,avoided:(Math.ceil(kg[0]/50)-bags[0])*1350,targets:[N,P,K],p:r(p)};
}
if(typeof module!=='undefined')module.exports=plan;
