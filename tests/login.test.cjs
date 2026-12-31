const {chromium}=require(process.env.PLAYWRIGHT_MODULE||'playwright');const fs=require('fs'),assert=require('assert');const root=require('path').resolve(__dirname,'..');
(async()=>{fs.mkdirSync(require('path').join(root,'test-results'),{recursive:true});const browser=await chromium.launch({...(process.env.CHROMIUM_PATH?{executablePath:process.env.CHROMIUM_PATH}:{}),headless:true,args:['--no-sandbox','--disable-dev-shm-usage','--disable-gpu']});const results=[];
for(const role of ['student','teacher']){
 const errors=[],badRequests=[];const page=await browser.newPage({viewport:{width:390,height:844},timezoneId:'Asia/Shanghai'});page.on('pageerror',e=>errors.push(e.message));const uid=role==='student'?'11111111-1111-4111-8111-111111111111':'33333333-3333-4333-8333-333333333333';
 await page.addInitScript(({uid,role})=>localStorage.setItem('studyflow_session',JSON.stringify({access_token:'test',refresh_token:'test',user:{id:uid,email:'test@example.local',user_metadata:{app_role:role}}})),{uid,role});
 await page.route('**/*',async r=>{
  const u=new URL(r.request().url());const json=data=>r.fulfill({status:200,contentType:'application/json',body:JSON.stringify(data)});
  if(u.pathname==='/'||u.pathname==='/app.js')return r.fulfill({status:200,contentType:u.pathname==='/'?'text/html':'application/javascript',body:fs.readFileSync(root+(u.pathname==='/'?'/index.html':u.pathname),'utf8')});
  if(u.pathname.startsWith('/rest/v1/')){
   const table=u.pathname.split('/').pop();
   if(table==='profiles')return json([{id:uid,username:'Test User',role,settings:{}}]);
   if(table==='teacher_profiles')return json(role==='teacher'?[{id:uid,name:'Teacher',subject:'化学',status:'approved'}]:[]);
   if(table==='student_profiles')return json([{id:'11111111-1111-4111-8111-111111111111',name:'Student',student_id:'1001'}]);
   if(table==='papers')return json([{id:1,title:'Local paper',subject:'化学',year:2025,exam_type:'模拟',content_status:'catalog'}]);
   if(table==='tasks')return json([{id:1,subject:'化学',title:'Today task',task_date:'2026-12-31',done:false}]);
   if(table==='question_items'){badRequests.push(u.href);return json([]);}
   return json([]);
  }
  if(u.pathname==='/api/teacher/questions')return json({questions:[{id:1,subject:'化学',stem:'Local question',options:['A','B','C','D'],answer:'B',analysis:'Local explanation',source_name:'Local test',difficulty:3}]});
  if(u.pathname==='/api/jobs')return json({job:{id:'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa',status:'queued'}});
  if(u.pathname==='/api/jobs/status')return json({job:{status:'succeeded',http_status:200,result:{items:[],pushed:false,practice:{id:8,subject:'化学',practice_date:'2026-12-31',chapter:'全随机',questions:[{question:'Local generated question',options:['A','B','C','D'],source:'Local test'}],answers:{}}}}});
  return json({});
 });
 await page.goto('https://audit.test/');await page.waitForFunction(()=>document.getElementById('loginScreen').classList.contains('hidden'),null,{timeout:10000});
 if(role==='teacher'){
  await page.waitForFunction(()=>document.getElementById('teacherIdentity').textContent.includes('Teacher'));
  for(const view of ['teacher','teacherPapers','teacherStudents']){await page.locator('[data-view="'+view+'"]').click();const visible=await page.locator('.view:visible').evaluateAll(es=>es.map(e=>e.id));assert.deepEqual(visible,[view]);}
 }else{
  for(const view of ['home','today','chinese','vocab','chem','bio','math','physics','banks','errors','stats','settings']){await page.evaluate(v=>switchView(v),view);await page.waitForTimeout(30);const visible=await page.locator('.view:visible').evaluateAll(es=>es.map(e=>e.id));assert.deepEqual(visible,[view],view);}
  await page.evaluate(()=>switchView('chem'));await page.locator('#chemCountNow').fill('1');await page.getByRole('button',{name:'开始 / 新建一组',exact:true}).first().click();await page.waitForFunction(()=>document.querySelector('#chemQuestions').textContent.includes('Local generated question'));
 }
 assert.deepEqual(errors,[],role);assert.deepEqual(badRequests,[],role);results.push({role,errors,passed:true});await page.close();
}
await browser.close();fs.writeFileSync(require('path').join(root,'test-results', 'login-flow-results.json'),JSON.stringify(results,null,2));console.log('STUDENT AND TEACHER LOGIN FLOWS PASS');})().catch(e=>{console.error(e);process.exit(1)});
