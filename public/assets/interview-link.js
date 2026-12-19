'use strict';
const interviewLink=document.getElementById('interview-link');
const logoutButton=document.getElementById('logout');
let accessCheck=0;
async function refreshInterviewLink(){
 const check=++accessCheck;
 interviewLink.hidden=true;
 if(logoutButton.hidden)return;
 try{
  const params=new URLSearchParams(location.search);
  const morning=params.get('delivery_period')==='morning' && params.get('morning_trial')!=='1';
  const headers=morning?{'X-Delivery-Period':'morning'}:{};
  const response=await fetch('/api/interviews/access',{cache:'no-store',headers});
  const data=await response.json();
  if(check!==accessCheck)return;
  interviewLink.hidden=!data.allowed;
  if(data.allowed && new URLSearchParams(location.search).get('interviews')==='1'){
   location.replace('/ops/interviews');
  }
 }catch{}
}
new MutationObserver(refreshInterviewLink).observe(logoutButton,{attributes:true,attributeFilter:['hidden']});
refreshInterviewLink();
