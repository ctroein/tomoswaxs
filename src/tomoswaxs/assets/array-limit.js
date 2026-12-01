/* Native number controls, with geometric steps for rendering-memory limits. */
(() => {
  function nextLimit(value,direction) {
    if(!Number.isFinite(value) || value<1)return 1;
    const exponent=Math.floor(Math.log2(value));
    const candidates=[];
    for(let n=Math.max(0,exponent-2);n<=exponent+2;n++) {
      for(const candidate of [2**n,1.5*2**n])
        if(Number.isSafeInteger(candidate) && candidate>=1)candidates.push(candidate);
    }
    const choices=candidates.filter(n=>direction>0 ? n>value : n<value);
    return choices.length ? (direction>0 ? Math.min(...choices) : Math.max(...choices)) : value;
  }
  if(typeof module!=='undefined' && module.exports) {module.exports={nextLimit};return;}
  function attach(doc) {
    const values=new WeakMap();
    const matches=el=>el?.id==='render-limit' || el?.id==='pref-array-limit';
    const remember=event=>{if(matches(event.target))values.set(event.target,Number(event.target.value));};
    function input(event) {
      const el=event.target;
      if(!matches(el))return;
      const previous=values.get(el),current=Number(el.value);
      // Typing/pasting produces InputEvent; native spinner arrows produce Event.
      if(event.inputType===undefined && Number.isFinite(previous) && current!==previous)
        el.value=nextLimit(previous,Math.sign(current-previous));
      values.set(el,Number(el.value));
    }
    for(const type of ['focusin','pointerdown','keydown'])doc.addEventListener(type,remember,true);
    doc.addEventListener('input',input,true);
    return ()=>{
      for(const type of ['focusin','pointerdown','keydown'])doc.removeEventListener(type,remember,true);
      doc.removeEventListener('input',input,true);
    };
  }
  window.nimArrayLimit={attach};
  attach(document);
})();
