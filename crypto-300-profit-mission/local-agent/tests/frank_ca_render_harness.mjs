import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import vm from 'node:vm';

// Runs the COMPLETE shipped browser app.js instead of extracting or mocking
// renderClusterReport. The DOM is deliberately small: actual Chrome behavior
// remains gated by the separate Mac fixture-browser acceptance.
const shipped=file=>readFileSync(new URL('../mission_agent/mission_control/static/'+file,import.meta.url),'utf8');
const source=['frank_ca_tasks.js','app.js'].map(shipped).join('\n');
const mint='22222222222222222222222222222222';
const jobId='aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa';
const fixture={
  mint,observed_at:1792683606,
  coverage:{snapshot_slots:{supply:101,account_batches:[101,101]},special_normalization_complete:false,top_accounts_resolved:1,deep_holders_scanned:1,rpc_endpoint_failures:{}},
  market:{status:'UNAVAILABLE',mint,chain:'solana',name:'FIXTURE_REPORT',symbol:'QA',main_pair:{}},
  metrics:{},assessment:{chain_permission_status:'UNRESOLVED',cluster_status:'WALLET_CLUSTER_UNRESOLVED'},
  token_profile:{status:'UNAVAILABLE'},holders:[],limitations:['FIXTURE_ONLY_NOT_CHAIN_DATA'],
  transaction_errors:[],
};

function harness(options = {}) {
  const elements=new Map();
  const classes={add(){},remove(){},toggle(){}};
  const element=(id)=>{
    if (!elements.has(id)) elements.set(id,{
      id,hidden:true,disabled:false,value:'',textContent:'',innerHTML:'',className:'',classList:classes,
      style:{},dataset:{},listeners:new Map(),
      addEventListener(name,callback){this.listeners.set(name,callback)},
      removeEventListener(name,callback){if(this.listeners.get(name)===callback) this.listeners.delete(name)},
      querySelector:()=>null,querySelectorAll:()=>[],appendChild(){},remove(){},focus(){},select(){},
      replaceChildren(){this.innerHTML='';this.childElementCount=0},
      insertAdjacentHTML(_,html){this.innerHTML+=html;this.childElementCount+=(html.match(/<tr role="row">/g)||[]).length},
    });
    return elements.get(id);
  };
  const store=options.store || new Map(),requests=[];
  let responseFor=options.responseFor || null;
  const context={
    document:{
      getElementById:element,querySelectorAll:()=>[],
      addEventListener(name,callback){options.documentListeners?.set(name,callback);},body:{appendChild(){}},createElement:()=>element('__created'),
    },
    window:{location:{hash:options.initialView ?? '#cluster'},addEventListener(){}},
    history:{replaceState(){}},
    navigator:{clipboard:{writeText:async()=>{}}},
    localStorage:{
      getItem:k=>{if(options.storageReadError) throw new Error('SecurityError');return store.get('local:'+k)||null;},
      setItem:(k,v)=>{if(options.storageWriteError) throw new Error('QuotaExceededError');store.set('local:'+k,v);},
      removeItem:k=>store.delete('local:'+k),
    },
    sessionStorage:{getItem:k=>store.get('session:'+k)||null,setItem:(k,v)=>store.set('session:'+k,v),removeItem:k=>store.delete('session:'+k)},
    fetch:async(url,options={})=>{
      requests.push({url,method:options.method||'GET'});
      if (responseFor) return responseFor(url,options);
      if (options.method==='POST') throw new TypeError('fixture submission failed');
      if(url==='/api/cluster-latest?mint='+encodeURIComponent(mint)+'&job_id='+jobId)
        return {ok:true,status:200,json:async()=>({...fixture,ca_job_id:jobId})};
      if(url==='/api/cluster-analysis?job_id='+jobId)
        return {ok:true,status:200,json:async()=>({job_id:jobId,mint,status:'DONE'})};
      // Other startup polling must not hit any real external service
      return await new Promise(()=>{});
    },
    setInterval:()=>0,clearInterval(){},setTimeout:options.setTimeout || (()=>0),clearTimeout:options.clearTimeout || (()=>{}),
    console:{warn(){},error(){}},
    Date:options.Date || Date,Math,Number,String,JSON,URL,URLSearchParams,Intl,
  };
  vm.createContext(context);
  if (options.initialMint) element('cluster-mint').value=options.initialMint;
  element('frank-buy-days').value='7';
  vm.runInContext(source,context,{timeout:2500,filename:'app.js'});
  // Evaluate the shipped audit scripts separately, after the entry point.
  // The Chrome fixture exercises the actual DOM and asset loader.
  if (options.signals) {
    for (const filename of ['frank_signals.js','frank_signal_activity.js']) {
      vm.runInContext(shipped(filename),context,{timeout:2500,filename});
    }
  }
  return {context,element,requests,store,setResponse(fn){responseFor=fn;}};
}

export {harness, fixture, jobId, mint, source, secondJob, pendingMint, selectSavedReport, deferred, tick};

const tick=()=>new Promise(resolve=>setImmediate(resolve));
const secondJob='bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb';

function selectSavedReport(h,id=jobId) {
  return h.element('cluster-reports').listeners.get('click')({
    target:{closest:()=>({dataset:{clusterReport:id}})},
  });
}

const pendingMint='33333333333333333333333333333333';

function deferred() {
  let resolve, reject;
  const promise=new Promise((yes,no)=>{resolve=yes;reject=no;});
  return {promise,resolve,reject};
}
