// Fixed-layout teaching cards. Match pixels, never look up a result by scenario.
function drawNumber(ctx,text,x,y){
  ctx.fillStyle='#16291f';ctx.font='bold 44px monospace';ctx.textBaseline='alphabetic';
  for(const [i,c] of [...text].entries())ctx.fillText(c,x+32*i,y);
}
function ink(ctx,x,y){
  const rgba=ctx.getImageData(x,y,32,54).data,bits=[];
  for(let i=0;i<rgba.length;i+=4)bits.push(rgba[i]<145?1:0);
  return bits;
}
function templates(){
  const c=document.createElement('canvas');c.width=32;c.height=54;
  const ctx=c.getContext('2d',{willReadFrequently:true});
  return Array.from('0123456789.',char=>{
    ctx.fillStyle='white';ctx.fillRect(0,0,32,54);drawNumber(ctx,char,0,42);
    return {char,bits:ink(ctx,0,0)};
  });
}
function readBox(ctx,x,y,refs){
  let s='';
  for(let j=0;j<5;j++){
    const bits=ink(ctx,x+j*32,y);
    if(!bits.some(Boolean))break;
    const scores=refs.map(ref=>({char:ref.char,error:bits.reduce((n,b,i)=>n+(b!==ref.bits[i]),0)})).sort((a,b)=>a.error-b.error);
    if(scores[0].error>40||scores[1].error-scores[0].error<12)return '';
    s+=scores[0].char;
  }
  return /^\d+(\.\d+)?$/.test(s)?s:'';
}
function renderCard(canvas,mode){
  const ctx=canvas.getContext('2d',{willReadFrequently:true}),refs=templates();
  ctx.fillStyle='#fff';ctx.fillRect(0,0,720,130);
  const labels=['N',mode==='unit'?'P / P₂O₅ ?':'P','K'];
  const entries=['230',mode==='unit'?'47.5':'26','230'];
  for(let i=0;i<3;i++){
    const x=i*240+16;
    ctx.fillStyle='#415d50';ctx.font='bold 24px sans-serif';
    ctx.fillText(labels[i],x,32);drawNumber(ctx,entries[i],x,99);
  }
  if(mode==='smudge'){
    ctx.fillStyle='#858477';ctx.fillRect(490,48,112,62);
    ctx.fillStyle='#69695f';for(let j=0;j<7;j++)ctx.fillRect(486+j*2,52+8*j,105,3);
  }
  return [16,256,496].map(x=>readBox(ctx,x,57,refs));
}
