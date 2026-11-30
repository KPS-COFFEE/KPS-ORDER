'use strict';
const {test}=require('node:test');
const assert=require('node:assert/strict');
const vm=require('node:vm');
const fs=require('node:fs');
const source=fs.readFileSync('public/ops.js','utf8');
const section=source.slice(source.indexOf('  let permissionRefreshBusy=false;'),source.indexOf('  new MutationObserver(hideUnavailableActions)'));
const flush = () => new Promise(resolve => setImmediate(resolve));
function harness({verified=true, ignoreAbort=false}={}) {
  const nodes=new Map(), attrs=new Set(), events={}, requests=[];
  const ownerDashboardCalls=[], productSalesCalls=[];
  const recordController=calls=>({
    pause(){calls.push('pause');},reset(){calls.push('reset');},
    resume(){calls.push('resume');return Promise.resolve(true);}
  });
  class Node {
    constructor(tag){this.tag=tag;this.children=[];this.hidden=false;this.inert=false;this.listeners={};this.isConnected=true;this.textContent='';}
    append(...xs){this.children.push(...xs);for(const x of xs)if(x.id)nodes.set('#'+x.id,x);}
    setAttribute(k,v){this[k]=v;}
    addEventListener(k,v){this.listeners[k]=v;}
    focus(){this.focused=true;}
    showModal(){this.open=true;}
    close(){this.open=false;}
    replaceChildren(){this.children=[];}
  }
  const shell=new Node('main');
  shell.children=[{value:'unsaved input',scrollTop:137}];
  nodes.set('#app-shell',shell);nodes.set('#modal-body',new Node('div'));nodes.set('#modal',new Node('dialog'));
  const notice=new Node('p');notice.hidden=true;nodes.set('#work-connection-notice',notice);
  const document={hidden:false,createElement:t=>new Node(t),body:new Node('body'),querySelectorAll:()=>[],documentElement:{setAttribute:k=>attrs.add(k),removeAttribute:k=>attrs.delete(k),hasAttribute:k=>attrs.has(k)},addEventListener:(k,v)=>events[k]=v};
  const state={user:{id:'employee',effective_permissions:['dispatch'],central_operations:false},csrf:'original',requestKeys:new Map(),chatHistory:new Map()};
  let now=1000000, nextId=0;
  const timers=new Map();
  const timeout=(fn,ms)=>{
    const id=++nextId;timers.set(id,{fn,at:now+ms});return id;
  };
  async function advance(ms){
    const end=now+ms;
    while(timers.size){
      const [id,t]=[...timers].sort((a,b)=>a[1].at-b[1].at)[0];
      if(t.at>end)break;
      now=t.at;timers.delete(id);t.fn();await flush();
    }
    now=end;
  }
  const context={document,state,ownerDashboardController:recordController(ownerDashboardCalls),productSalesController:recordController(productSalesCalls),trialMode:false,
    window:{navigator:{onLine:true},addEventListener:(k,v)=>events[k]=v},AbortController,JSON,
    Date:class extends Date {static now(){return now;}},performance:{now:()=>now},
    tr:(_,en)=>en,$:(s,root)=>s==='button'?root.children[0].children.find(x=>x.tag==='button'):nodes.get(s),
    setTimeout:timeout,clearTimeout:id=>timers.delete(id),api:(path,options)=>new Promise((resolve,reject)=>{
      requests.push({path,options,resolve,reject,at:now});
      if(!ignoreAbort)options.signal.addEventListener('abort',()=>reject(new Error('timeout')));
    }),
    showLogin:()=>{context.endEmployeeAccess();state.user=null;context.setEmployeeAccessPending(false);shell.hidden=true;},
    setStatus(){},closeModal(){},renderBrandSwitch(){},navigation(){},loadPage:async()=>true,hideUnavailableActions(){}};
  vm.createContext(context);vm.runInContext(section,context);
  if(verified)context.beginEmployeeAccess();
  const success=()=>requests.at(-1).resolve({user:{...state.user},csrf_token:'verified'});
  return {context,document,state,nodes,attrs,events,timers,requests,ownerDashboardCalls,productSalesCalls,shell,notice,advance,
    hooks:{check:context.refreshEmployeeAccess,pending:context.setEmployeeAccessPending},success};
}
test('a timed-out check leaves recent verified work editable and retries in the background',async()=>{
  const h=harness(),draft=h.shell.children[0];
  const check=h.hooks.check();
  await h.advance(5000);await check;
  assert.equal(h.requests.length,1);assert(h.requests[0].options.signal.aborted);
  assert.equal(h.shell.inert,false);assert(!h.attrs.has('data-work-access-pending'));
  assert.equal(h.notice.hidden,false);assert.deepEqual(h.ownerDashboardCalls,[]);assert.deepEqual(h.productSalesCalls,[]);
  draft.value+=' edited offline';
  await h.advance(5000);
  assert(h.requests.length>=2,'automatic retry');
  h.success();await flush();
  assert.equal(h.shell.children[0],draft);assert.equal(draft.value,'unsaved input edited offline');assert.equal(draft.scrollTop,137);
  assert.equal(h.state.csrf,'verified');assert.equal(h.notice.hidden,true);
  assert(h.requests.every(({path,options})=>path==='/api/session' && (!options.method || options.method==='GET')));
});
for(const status of [undefined,429,500,503])test(`transient ${status||'network'} failure keeps verified work editable`,async()=>{
  const h=harness(), p=h.hooks.check();
  h.requests[0].reject(Object.assign(new Error('temporary'),{status}));await p;
  assert(!h.attrs.has('data-work-access-pending'));assert.equal(h.shell.inert,false);assert.equal(h.notice.hidden,false);assert.equal(h.state.user.id,'employee');
});
test('an offline screen locks when its last confirmation expires and unlocks only after fresh verification',async()=>{
  const h=harness(),draft=h.shell.children[0];
  h.context.window.navigator.onLine=false;h.events.offline();
  await h.advance(29999);
  assert.equal(h.shell.inert,false);assert.equal(h.notice.hidden,false);
  await h.advance(1);
  assert.equal(h.shell.inert,true);assert(h.attrs.has('data-work-access-pending'));assert.equal(h.requests.length,0);
  assert.equal(h.ownerDashboardCalls.filter(x=>x==='pause').length,1);assert.equal(h.productSalesCalls.filter(x=>x==='pause').length,1);
  h.context.window.navigator.onLine=true;h.events.online();
  assert.equal(h.shell.inert,true);h.success();await flush();
  assert.equal(h.shell.inert,false);assert.equal(h.shell.children[0],draft);
});
for(const page of ['ownerDashboard','productSales'])test(`a confirmed resume restarts the active ${page} controller`,async()=>{
  const h=harness();
  h.state.page=page;
  h.document.hidden=true;h.events.visibilitychange();
  h.document.hidden=false;h.events.visibilitychange();
  assert(h.shell.inert);assert.deepEqual(h.ownerDashboardCalls,['pause']);assert.deepEqual(h.productSalesCalls,['pause']);
  h.success();await flush();
  assert(!h.shell.inert);
  assert.deepEqual(h.ownerDashboardCalls,page==='ownerDashboard'?['pause','resume']:['pause']);
  assert.deepEqual(h.productSalesCalls,page==='productSales'?['pause','resume']:['pause']);
});
test('an unverified session cannot use the transient grace period',async()=>{
  const h=harness({verified:false}), check=h.hooks.check();
  h.requests[0].reject(new Error('offline'));await check;
  assert(h.shell.inert);assert(h.attrs.has('data-work-access-pending'));
});
test('a malformed or intercepted 200 cannot sign out a recently verified employee or extend access',async()=>{
  for(const body of [{},null,{user:{id:'employee'}},{user:'invalid',csrf_token:'token'}]){
    const h=harness(),draft=h.shell.children[0];
    await h.advance(1500);const pending=h.hooks.check();
    // The transport represents non-JSON successful reads (e.g. an intermediary
    // HTML response) as {}, and a JSON null or incomplete envelope as received.
    h.requests[0].resolve(body);await pending;
    assert.equal(h.shell.children[0],draft);assert.equal(h.state.user.id,'employee');
    assert.equal(h.state.csrf,'original');assert.equal(h.shell.inert,false);assert.equal(h.notice.hidden,false);
    h.context.window.navigator.onLine=false;h.events.offline();
    await h.advance(28500);
    assert.equal(h.shell.inert,true);assert(h.attrs.has('data-work-access-pending'));
  }
});
for(const status of [401,403])test(`confirmed ${status} revokes rather than displaying a recovery state`,async()=>{const h=harness();const p=h.hooks.check();h.requests[0].reject(Object.assign(new Error('denied'),{status}));await p;assert.equal(h.state.user,null);assert.equal(h.attrs.size,0);assert.equal(h.shell.hidden,true);});
test('reauthentication and mismatched identity revoke',async()=>{for(const data of [{user:null},{user:null,csrf_token:null},{user:{id:'employee'},csrf_token:null},{user:{id:'other'},csrf_token:'x'},{user:{id:'employee',role:'customer'},csrf_token:'x'},{user:{id:'employee',active:false},csrf_token:'x'},{user:{id:'employee'},csrf_token:'x',reauthentication_required:true}]){const h=harness(),p=h.hooks.check();h.requests[0].resolve(data);await p;assert.equal(h.state.user,null);}});
test('an old response cannot reveal work after a background resume',async()=>{const h=harness();let p=h.hooks.check();h.document.hidden=true;h.events.visibilitychange();h.document.hidden=false;h.events.visibilitychange();assert.equal(h.requests.length,1);h.success();await p;assert(h.attrs.has('data-work-access-pending'));assert.equal(h.requests.length,2);h.success();await new Promise(resolve=>setImmediate(resolve));assert.equal(h.attrs.size,0);});
test('the scheduled check coalesces focus and manual checks without blanking work',async()=>{
  const h=harness();
  await h.advance(4999);assert.equal(h.requests.length,0);
  await h.advance(1001);assert.equal(h.requests.length,1);
  h.events.focus();h.events.focus();void h.hooks.check();assert.equal(h.requests.length,1);assert.equal(h.attrs.size,0);
  h.success();await flush();assert.equal(h.state.csrf,'verified');
});
for(const oldStatus of [200,403])test(`a delayed ${oldStatus} cannot affect a new login for the same employee`,async()=>{
  const h=harness({ignoreAbort:true}), pending=h.hooks.check(), old=h.requests[0];
  h.context.endEmployeeAccess();
  h.state.user={id:'employee',role:'admin',effective_permissions:[]};h.state.csrf='new-login';
  h.context.beginEmployeeAccess();
  if(oldStatus===403)old.reject(Object.assign(new Error('old denial'),{status:403}));
  else old.resolve({user:{id:'employee',role:'owner'},csrf_token:'obsolete'});
  await pending;
  assert.equal(h.state.user.role,'admin');assert.equal(h.state.csrf,'new-login');
});
test('every open tab independently revokes on its next access check',async()=>{const tabs=[harness(),harness()];await Promise.all(tabs.map(async h=>{const p=h.hooks.check();h.requests[0].resolve({user:null});await p;}));for(const h of tabs)assert.equal(h.state.user,null);});

test('branch-only scope change keeps work masked until confirmed scoped render',async()=>{
 const h=harness();h.state.user.branch_ids=['b1'];h.state.branches=[{id:'b1'}];h.state.filters={branch_id:'b1'};h.state.orders=[{id:'old-private-order'}];h.nodes.get('#modal').open=true;h.state.closureDirty=true;
 let finish;h.context.loadPage=()=>new Promise(resolve=>{finish=resolve;});
 const p=h.hooks.check();h.requests[0].resolve({user:{...h.state.user,branch_ids:['b2']},csrf_token:'scope-token'});
 await new Promise(resolve=>setImmediate(resolve));
 assert.deepEqual(h.ownerDashboardCalls,['reset','pause'],'Revoked scope must clear owner data before the scoped rebuild completes');
  assert.deepEqual(h.productSalesCalls,h.ownerDashboardCalls,'Product report must follow the same verified access lifecycle');
 assert(h.attrs.has('data-work-access-pending'));assert.equal(h.state.orders.length,0);assert.equal(h.state.branches.length,0);assert.equal(h.state.filters.branch_id,'');assert.equal(h.nodes.get('#modal').open,false);assert.equal(h.state.closureDirty,false);
 finish(true);await p;assert.equal(h.attrs.size,0);
});
test('failed or queued scope rebuild is never cleared by the next unchanged session',async()=>{
 const h=harness();let reloads=0;h.context.loadPage=async()=>{reloads++;return reloads>1;};
 let p=h.hooks.check();h.requests.at(-1).resolve({user:{...h.state.user,effective_permissions:[]},csrf_token:'changed'});await p;
 assert(h.attrs.has('data-work-access-pending'));
 p=h.hooks.check();h.success();await p;
 assert.equal(reloads,2);assert.equal(h.attrs.size,0);
});
test('background generation change during scoped rebuild cannot unmask a stale render',async()=>{
 const h=harness();let finish;h.context.loadPage=()=>new Promise(resolve=>{finish=resolve;});
 const p=h.hooks.check();h.requests[0].resolve({user:{...h.state.user,role:'driver'},csrf_token:'new-role'});await new Promise(resolve=>setImmediate(resolve));
 h.document.hidden=true;h.events.visibilitychange();finish(true);await p;assert(h.attrs.has('data-work-access-pending'));
});

test('four active workspaces keep drafts through repeated brief failures and bound their session traffic',async()=>{
  const roles=['owner','delivery_manager','driver','admin'];
  const tabs=roles.map(role=>{
    const h=harness({verified:false});
    h.state.user.role=role;h.context.beginEmployeeAccess();
    return {h,handled:0,failures:0,failNext:false};
  });
  for(let second=1;second<=360;second++){
    await Promise.all(tabs.map(async tab=>{
      const {h}=tab;
      if(second%119===0)tab.failNext=true;
      await h.advance(1000);
      if(h.requests.length>tab.handled){
        assert.equal(h.requests.length-tab.handled,1,'at most one unresolved check per tab');
        const request=h.requests[tab.handled++];
        if(tab.failNext){
          request.reject(Object.assign(new Error('temporary'),{status:503}));
          tab.failures++;tab.failNext=false;
        }else h.success();
        await flush();
      }
      assert.equal(h.shell.inert,false);
      assert.equal(h.shell.children[0].value,'unsaved input');
    }));
  }
  for(const {h,failures} of tabs){
    assert(failures>=2);
    assert(h.requests.length>=50 && h.requests.length<85);
    assert(h.requests.every(request=>request.path==='/api/session'&&!request.options.method));
    assert.deepEqual(h.ownerDashboardCalls,[]);assert.deepEqual(h.productSalesCalls,[]);
  }
});

test('central branch grants distinguish access changes from map labels and set order',()=>{
  const {context}=harness();
  const brand={id:'kps',branch_ids:['two','one'],branches:[{id:'one',city:'old'}]};
  const user={id:'employee',role:'owner',central_operations:{brands:[brand]}};
  const key=context.employeeAccessScope(user);
  const compare=overrides=>context.employeeAccessScope({...user,central_operations:{brands:[{...brand,...overrides}]}});
  assert.equal(compare({branch_ids:['one','two'],branches:[{id:'one',city:'new'}]}),key);
  assert.notEqual(compare({branch_ids:['one']}),key);
});

test('a sustained six-second link completes its retry without extending the 30-second display deadline',async()=>{
  const h=harness(), draft=h.shell.children[0];
  const first=h.hooks.check();await h.advance(5000);await first;
  assert(h.requests[0].options.signal.aborted);
  await h.advance(2500);assert.equal(h.requests.length,2);
  await h.advance(6000);assert.equal(h.requests[1].options.signal.aborted,false);
  h.success();await flush();
  assert.equal(h.shell.inert,false);assert.equal(h.notice.hidden,true);
  assert.equal(h.shell.children[0],draft);
  await h.advance(6000);assert.equal(h.requests.length,3);
  await h.advance(6000);assert.equal(h.requests[2].options.signal.aborted,false);
  h.success();await flush();
  assert.equal(h.notice.hidden,true);assert.equal(h.shell.inert,false);
  h.context.window.navigator.onLine=false;h.events.offline();
  await h.advance(30000);
  assert.equal(h.shell.inert,true);
});
