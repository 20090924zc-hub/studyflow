const SB_URL = 'https://dxacyrcgwzooaowodqyb.supabase.co';
    const SB_KEY = 'sb_publishable_PiFTtg0yL-GgF6a2SfMgTQ_sP5HDqze';

    let session = null, profile = { username: '同学' };
    let tasks = [], words = [], essays = [], errors = [], banks = [], expressions = [];
    let dailyNewWords = 2;
    let prompts = [], promptFilter = '全部';
    let accountRole = 'student', teacherStudents = [], teacherQuestions = [], teacherTasks = [], teacherSelectedQuestions = new Set();
    let papers = [];
    let practiceRows = [];
    let assignedTasks = [];
    let teacherSubmissions = [];
    let currentAssignedTask = null;
    let currentWordIndex = 0, reviewedToday = 0;

    const subjects = [
      {name:'语文', icon:'文', color:'#cf8a78', progress:0, desc:'议论文题库 · AI作文批改'},
      {name:'数学', icon:'∑', color:'#7399bd', progress:0, desc:'试卷库 · 作业解析 · 错题库'},
      {name:'英语', icon:'Aa', color:'#8f84b6', progress:0, desc:'单词复习 · 作文表达积累'},
      {name:'物理', icon:'⚛', color:'#6d9aaf', progress:0, desc:'试卷库 · 作业解析 · 错题库'},
      {name:'化学', icon:'⚗', color:'#73a78e', progress:0, desc:'每日练习 · 重难点 · 易错专项'},
      {name:'生物', icon:'DNA', color:'#d18c9b', progress:0, desc:'每日练习 · 知识点背诵 · 错题库'}
    ];

    function esc(s){ return String(s == null ? '' : s).replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c])); }
    function formatDate(){ const d = new Date(); return d.getFullYear() + '年' + (d.getMonth()+1) + '月' + d.getDate() + '日'; }

    // ---------- 账号 ----------
    function saveSession(s){ session = s; localStorage.setItem('studyflow_session', JSON.stringify(s)); }
    function clearSession(){ session = null; localStorage.removeItem('studyflow_session'); }

    async function authFetch(path, body){
      const res = await fetch(SB_URL + path, {
        method: body ? 'POST' : 'GET',
        headers: { 'apikey': SB_KEY, 'Content-Type': 'application/json' },
        body: body ? JSON.stringify(body) : undefined
      });
      const data = await res.json().catch(() => ({}));
      if(!res.ok) throw new Error(data.error_description || data.msg || data.message || ('请求失败 ' + res.status));
      return data;
    }

    function switchLoginRole(){
      const role = document.getElementById('loginRole').value;
      document.getElementById('loginAccount').placeholder = role === 'student' ? '学号' : '教师账号';
      document.getElementById('loginSubjectWrap').style.display = role === 'teacher' ? 'block' : 'none';
      document.getElementById('loginUsername').placeholder = role === 'student' ? '姓名（注册时填写）' : '教师姓名（注册时填写）';
    }

    function internalEmail(role, account){
      return String(account).trim().toLowerCase() + (role === 'student' ? '@student.studyflow.local' : '@teacher.studyflow.local');
    }

    async function doLogin(){
      const role = document.getElementById('loginRole').value;
      const account = document.getElementById('loginAccount').value.trim();
      const password = document.getElementById('loginPassword').value;
      const err = document.getElementById('loginError');
      err.textContent = '';
      if(!account || !password){ err.textContent = '请填写账号和密码'; return; }
      try {
        const d = await authFetch('/auth/v1/token?grant_type=password', {email:internalEmail(role, account), password});
        saveSession({access_token:d.access_token, refresh_token:d.refresh_token, expires_at:d.expires_at, user:d.user});
        await enterApp();
      } catch(e){ err.textContent = '登录失败：' + e.message; clearSession(); }
    }

    async function doSignup(){
      const role = document.getElementById('loginRole').value;
      const account = document.getElementById('loginAccount').value.trim();
      const password = document.getElementById('loginPassword').value;
      const username = document.getElementById('loginUsername').value.trim();
      const err = document.getElementById('loginError');
      err.textContent = '';
      if(!account || !username || password.length < 6){ err.textContent = '请填写账号、姓名，密码至少 6 位'; return; }
      try {
        const d = await authFetch('/auth/v1/signup', {email:internalEmail(role, account), password, data:{username, account, app_role:role,subject:document.getElementById('loginSubject').value}});
        if(!d.access_token){ err.textContent = '注册未完成，请检查 Supabase 邮箱确认设置'; return; }
        saveSession({access_token:d.access_token, refresh_token:d.refresh_token, expires_at:d.expires_at, user:d.user});
        if(role === 'student'){
          await sb('student_profiles', {query:'id=eq.'+d.user.id+'&select=id&limit=1'});
          await enterApp(); toast('学生账号注册成功');
        } else {
          await sb('teacher_profiles', {query:'id=eq.'+d.user.id+'&select=id&limit=1'});
          clearSession();
          err.textContent = '教师注册申请已提交，请等待管理员审批后再登录';
        }
      } catch(e){ err.textContent = '注册失败：' + e.message; clearSession(); }
    }

    async function refreshToken(){
      if(refreshPromise) return refreshPromise;
      if(!session || !session.refresh_token) throw Error('登录已过期，请重新登录');
      const userId=session.user.id;
      refreshPromise=(async()=>{ const d=await authFetch('/auth/v1/token?grant_type=refresh_token',{refresh_token:session.refresh_token}); if(!session||session.user.id!==userId)throw Error('账号已变更'); saveSession({access_token:d.access_token,refresh_token:d.refresh_token,expires_at:d.expires_at,user:d.user}); })();
      try { await refreshPromise; } finally { refreshPromise=null; }
    }
    async function enterApp(){
      try {
        const rows = await sb('profiles', {query:'id=eq.'+session.user.id+'&select=*&limit=1'});
        if(rows && rows[0]) profile = rows[0];
        const declaredRole = profile.role === 'teacher' || (session.user.user_metadata || {}).app_role === 'teacher' ? 'teacher' : 'student';
        if(declaredRole === 'teacher'){
          const tr = await sb('teacher_profiles', {query:'id=eq.'+session.user.id+'&select=*&limit=1'});
          if(!tr || !tr[0] || tr[0].status !== 'approved'){
            clearSession();
            document.getElementById('loginScreen').classList.remove('hidden');
            document.getElementById('loginError').textContent = '教师账号还没有通过管理员审批';
            return;
          }
          accountRole = 'teacher';
        } else {
          accountRole = 'student';
        }
        await loadAll();
        document.getElementById('loginScreen').classList.add('hidden');
        init();
        applyRoleUI();
        if(accountRole === 'teacher'){
          const who = await sb('teacher_profiles', {query:'id=eq.'+session.user.id+'&select=name,subject&limit=1'});
          if(who && who[0]) document.getElementById('teacherIdentity').textContent = who[0].name + ' · ' + who[0].subject + '教师';
          switchView('teacher'); await loadTeacherData();
        } else {
          switchView('home');
        }
      } catch(e){
        document.getElementById('loginScreen').classList.remove('hidden');
        document.getElementById('loginError').textContent = '数据暂未加载完成，可重新登录重试 '+e.message;
      }
    }

    function applyRoleUI(){
      const isTeacher = accountRole === 'teacher';
      const teacherViews = ['teacher','teacherPapers','teacherStudents'];
      document.querySelectorAll('.nav button').forEach(btn => {
        const isTeacherButton = teacherViews.includes(btn.dataset.view);
        btn.style.display = isTeacher ? (isTeacherButton ? '' : 'none') : (isTeacherButton ? 'none' : '');
      });
      document.querySelectorAll('.view').forEach(view => {
        const isT = teacherViews.includes(view.id);
        view.style.display = (isTeacher !== isT) ? 'none' : '';
      });
      const quick=document.getElementById('topQuick'), settings=document.getElementById('topSettings');
      if(quick) quick.style.display = isTeacher ? 'none' : '';
      if(settings) settings.style.display = isTeacher ? 'none' : '';
      const label=document.querySelector('.profile-mini .profile-text span');
      if(label) label.textContent = isTeacher ? '教师端' : '学生端';
      document.getElementById('teacherNav').style.display = isTeacher ? '' : 'none';
    }

    function logout(){ clearSession(); sessionStorage.clear(); location.replace('/'); }

    // ---------- 数据库 ----------
    async function sb(table,opts={}){
      const uid=session&&session.user.id;
      if(!uid)throw Error('请先登录');
      const query=opts.query||'select=*';
      const paginated=(!opts.method||opts.method==='GET')&&!/(?:^|&)limit=/.test(query);
      const all=[];
      let offset=0;
      do {
        const q=query+(paginated?'&limit=250&offset='+offset:'');
        const send=()=>fetch(SB_URL+'/rest/v1/'+table+'?'+q,{method:opts.method||'GET',headers:Object.assign({apikey:SB_KEY,Authorization:'Bearer '+session.access_token,'Content-Type':'application/json'},opts.prefer?{Prefer:opts.prefer.replace('return:','return=')}:{}),body:opts.body!==undefined?JSON.stringify(opts.body):undefined});
        let res=await send();
        if(res.status===401){await refreshToken();res=await send();}
        if(!session||session.user.id!==uid)throw Error('账号已变更，已忽略旧请求');
        const raw=await res.text();let data=null;
        try{data=raw?JSON.parse(raw):null;}catch(e){throw Error('数据库返回格式异常');}
        if(!res.ok)throw Error(data&&data.message||'数据库请求失败 '+res.status);
        if(!paginated||!Array.isArray(data))return data;
        all.push(...data);if(data.length<250)return all;offset+=250;
      }while(true);
    }
    async function loadAll(){
      const results = await Promise.all([
        sb('tasks', {query:'select=*&order=created_at.asc'}),
        sb('words', {query:'select=*&order=created_at.asc'}),
        sb('essays', {query:'select=*&order=created_at.desc'}),
        sb('errors', {query:'select=*&order=created_at.desc'}),
        sb('public_banks', {query:'deleted_at=is.null&select=*&order=created_at.desc'}),
        sb('english_expressions', {query:'select=*&order=created_at.desc'}),
        sb('essay_prompts', {query:'select=*&order=created_at.desc'}),
        sb('papers', {query:'deleted_at=is.null&select=*&order=created_at.desc'}),
        sb('practice_daily', {query:'select=*&order=practice_date.desc'}),
        sb('teacher_tasks', {query:'select=*&order=created_at.desc'}),
        sb('assignments',{query:'select=*&order=created_at.desc'}),
        sb('word_review_events',{query:'select=*&order=reviewed_at.desc'})
      ]);
      tasks = results[0] || []; words = results[1] || []; essays = results[2] || []; errors = results[3] || []; banks = results[4] || []; expressions = results[5] || []; prompts = results[6] || []; papers = results[7] || []; practiceRows = results[8] || []; assignedTasks = results[9] || []; assignments=(results[10]||[]).filter(a=>a.user_id===session.user.id);wordEvents=results[11]||[];
      dailyNewWords = Number((profile.settings || {}).daily_new_words || 2);
      await prepareTodayNewWords();
    }

    // ---------- 页面 ----------
    function init(){
      const name = profile.username || '同学';
      document.getElementById('profileName').textContent = name;
      document.getElementById('greeting').textContent = '你好，' + name;
      document.getElementById('avatar').textContent = name.slice(0,1);
      document.getElementById('settingsUser').textContent = name + ' · ' + (session.user.email || '');
      document.getElementById('todayDate').textContent = formatDate();
      syncPlanToggles();
      document.getElementById('chemCountText').textContent = pCount('化学');
      document.getElementById('bioCountText').textContent = pCount('生物');
      renderWordChart();renderAssignmentHistory();renderSubjects(); renderTasks(); renderAssignedTasks(); updateWordStats(); showCurrentWord(); renderStats(); renderBanks(); renderErrors(); renderExpressions(); renderPrompts(); renderEssayHistory(); renderPapers();
    }

    function switchView(id) {
      const teacherViews = ['teacher','teacherPapers','teacherStudents'];
      if(accountRole === 'teacher' && !teacherViews.includes(id)){ return; }
      if(accountRole === 'student' && teacherViews.includes(id)){ return; }
      document.querySelectorAll('.view').forEach(v => v.classList.toggle('active', v.id === id));
      document.querySelectorAll('.nav button').forEach(b => b.classList.toggle('active', b.dataset.view === id));
      const titles = {home:'学习总览',today:'今日任务',chinese:'语文作文',vocab:'英语词汇',chem:'化学每日练习',bio:'生物每日练习',math:'数学每日一题',physics:'物理每日一题',banks:'公共题库',errors:'我的错题',stats:'学习统计',settings:'设置',teacher:'教师工作台',teacherPapers:'试卷库',teacherStudents:'查看学生情况'};
      document.getElementById('pageTitle').textContent = titles[id];
      if(id === 'chem') ensurePracticeView('化学', 'chem');
      if(id === 'bio') ensurePracticeView('生物', 'bio');
      if(id === 'vocab') ensureDailyEnglish();
      if(id === 'math') ensurePracticeView('数学', 'math');
      if(id === 'physics') ensurePracticeView('物理', 'physics');
      window.scrollTo({top:0,behavior:'smooth'});
    }
    document.querySelectorAll('.nav button').forEach(b => b.addEventListener('click', () => switchView(b.dataset.view)));

    function renderSubjects() {
      subjects.forEach(s => {
        const list = tasks.filter(t => t.subject === s.name&&t.task_date===localDay()).concat(practiceRows.filter(r=>r.subject.replace('背诵','')===s.name&&r.practice_date===localDay()).map(r=>({done:!!r.completed_at})));
        const done = list.filter(t => t.done).length;
        s.progress = list.length ? Math.round(done / list.length * 100) : 0;
      });
      document.getElementById('subjectGrid').innerHTML = subjects.map(s => `<div class="card subject-card" style="--subject:${s.color}"><div class="subject-head"><div class="subject-name"><span class="subject-dot" style="background:${s.color}22;color:${s.color}">${s.icon}</span>${s.name}</div><small>${s.progress}%</small></div><div class="desc">${s.desc}</div><div class="progress"><i style="width:${s.progress}%"></i></div><div class="subject-foot"><span>${s.name==='化学'?(planEnabled('chem')?'每日任务已开启':'每日提醒已关闭'):s.name==='生物'?(planEnabled('bio')?'每日任务已开启':'每日提醒已关闭'):'按需安排'}</span><span>查看 →</span></div></div>`).join('');
    }

    function computeStreak(){
      const set = new Set();
      practiceRows.forEach(r => { if(r.completed_at) set.add(businessDay(new Date(r.completed_at))); });
      tasks.forEach(t => { if(t.done && t.task_date) set.add(String(t.task_date).slice(0,10)); });
      let streak = 0;
      const d = new Date();
      if(!set.has(businessDay(d))) d.setDate(d.getDate()-1);
      while(set.has(businessDay(d))){ streak++; d.setDate(d.getDate()-1); }
      return streak;
    }

    // ---------- 今日任务 ----------
    function renderTasks() {
      const todayTasks=tasks.filter(t=>t.task_date===localDay());
      const done = todayTasks.filter(t => t.done).length;
      const el = document.getElementById('taskList');
      if(!todayTasks.length){
        el.innerHTML = '<div style="padding:28px;text-align:center;color:var(--muted);font-size:13px">还没有任务，点右上角「添加任务」开始今天的计划吧</div>';
      } else {
        el.innerHTML = todayTasks.map(t => {const i=tasks.indexOf(t); return `<div class="task-row"><button class="check ${t.done?'done':''}" onclick="toggleTask(${i})">${t.done?'✓':''}</button><div class="task-body"><strong style="${t.done?'text-decoration:line-through;color:var(--muted)':''}">${esc(t.title)}</strong><span>${esc(t.duration||'')}</span></div><span class="task-tag">${esc(t.subject)}</span></div>`;}).join('');
      }
      const pct = todayTasks.length ? Math.round(done/todayTasks.length*100) : 0;
      document.getElementById('completionStat').textContent = pct + '%';
      document.getElementById('taskSubtitle').textContent = `已完成 ${done} / ${todayTasks.length} 项。完成后会计入学习记录。`;
      document.getElementById('streakNum').textContent = computeStreak();
    }

    async function toggleTask(i) {
      const t = tasks[i];
      t.done = !t.done; renderTasks();
      try {
        await sb('tasks', {method:'PATCH', query:'id=eq.'+t.id, body:{done:t.done}, prefer:'return=minimal'});
        renderStats();renderSubjects();toast(t.done ? '任务已完成，做得很好' : '已取消完成状态');
      } catch(e){ t.done = !t.done; renderTasks(); toast('保存失败：' + e.message); }
    }

    async function addTask() {
      const title = document.getElementById('newTaskName').value.trim();
      if(!title){ toast('请填写任务名称'); return; }
      const subject = document.getElementById('newTaskSubject').value;
      const duration = '约 ' + document.getElementById('newTaskTime').value;
      try {
        const rows = await sb('tasks', {method:'POST', body:{title, subject, duration,task_date:localDay()}, prefer:'return=representation'});
        tasks.push(rows[0]);
        closeModal('taskModal'); renderTasks();renderStats();renderSubjects(); toast('已加入今日任务');
        document.getElementById('newTaskName').value = '';
      } catch(e){ toast('添加失败：' + e.message); }
    }

    // ---------- 语文作文 ----------
    const promptTypes = ['全部','高考','模拟考','期末','半期','月考','诊断性'];
    const promptExamMap = {'期末':'期末考试','半期':'半期考试','诊断性':'诊断性考试','模拟考':'模拟考','月考':'月考','高考':'高考'};

    function switchChineseTab(tab){
      document.getElementById('cnBankPanel').style.display = tab === 'bank' ? 'block' : 'none';
      document.getElementById('cnHistoryPanel').style.display = tab === 'history' ? 'block' : 'none';
      document.getElementById('cnTabBank').classList.toggle('active', tab === 'bank');
      document.getElementById('cnTabHistory').classList.toggle('active', tab === 'history');
      if(tab === 'history') renderEssayHistory();
    }

    function setPromptFilter(t){ promptFilter = t; renderPrompts(); }

    function renderPrompts(){
      const row = document.getElementById('promptFilterRow');
      const list = document.getElementById('promptList');
      row.innerHTML = promptTypes.map(t => {
        const n = t === '全部' ? prompts.length : prompts.filter(p => (p.exam_type||'') === t).length;
        return `<button class="filter ${promptFilter === t ? 'active' : ''}" onclick="setPromptFilter('${t}')">${t} ${n}</button>`;
      }).join('');
      const items = promptFilter === '全部' ? prompts : prompts.filter(p => (p.exam_type||'') === promptFilter);
      if(!items.length){ list.innerHTML = '<div class="card" style="padding:24px;color:var(--muted);font-size:13px">这个分类下还没有作文题，点右上角「收录作文题」添加。</div>'; return; }
      list.innerHTML = items.map(p => `<div class="card" style="padding:20px"><div style="display:flex;justify-content:space-between;gap:10px;flex-wrap:wrap"><b>${esc(p.title)}</b><span class="pill">${esc(p.exam_type)}${p.year ? ' · ' + p.year : ''}${p.region ? ' · ' + esc(p.region) : ''}</span></div><p style="color:#6f635d;font-size:13px;line-height:1.75;margin:12px 0 14px">${esc(p.prompt || '')}</p><div style="display:flex;justify-content:space-between;align-items:center;gap:10px;flex-wrap:wrap"><span style="color:var(--muted);font-size:12px">来源：${esc(p.source || '公共')}</span><button class="primary" onclick="openEssayWithPrompt(${p.id})">用这道题写</button></div></div>`).join('');
    }

    function openEssayWithPrompt(id){
      const p = prompts.find(x => String(x.id) === String(id));
      if(!p) return;
      selectedEssayPrompt=p;
      document.getElementById('essayPromptText').value=p.prompt||'';
      document.getElementById('essayTitle').value = p.title;
      document.getElementById('essayExam').value = promptExamMap[p.exam_type] || '高考';
      document.getElementById('essayResult').style.display = 'none';
      document.getElementById('essayText').placeholder = '题目材料：' + (p.prompt || '') + '\n\n把作文正文粘贴到这里。';
      openModal('essayModal');
    }

    async function submitPrompt(){
      const title = document.getElementById('promptTitle').value.trim();
      const text = document.getElementById('promptText').value.trim();
      if(!title || !text){ toast('请填写题目主题和作文材料'); return; }
      const body = {title, prompt:text, exam_type:document.getElementById('promptExam').value, region:document.getElementById('promptRegion').value.trim(), year:Number(document.getElementById('promptYear').value)||null, source:'公共'};
      try {
        const rows = await sb('essay_prompts', {method:'POST', body, prefer:'return=representation'});
        prompts.unshift(rows[0]); renderPrompts(); closeModal('promptModal'); toast('已收录到作文题库');
        document.getElementById('promptTitle').value=''; document.getElementById('promptText').value=''; document.getElementById('promptRegion').value='';
      } catch(e){ toast('收录失败：' + e.message); }
    }

    function essayScore(e){
      if(typeof e.score==='number'&&e.score>=0&&e.score<=60)return e.score;
      const t=String(e.result||'').replace(/满分\s*60\s*分?/g,'').replace(/[（(]\s*[）)]/g,'');
      const m=t.match(/(?:总分|得分)\s*[：:]?\s*(\d{1,2}(?:\.\d+)?)/);return m&&Number(m[1])<=60?Number(m[1]):null;
    }
    function renderEssayHistory(){
      const statsEl = document.getElementById('essayStats');
      const box = document.getElementById('essayHistory');
      const list = essays || [];
      if(!list.length){ statsEl.textContent = '还没有作文记录。写完一篇提交批改，就会出现在这里。'; box.innerHTML=''; return; }
      const scored = list.map(essayScore).filter(x => x !== null);
      const avg = scored.length ? (scored.reduce((a,b)=>a+b,0)/scored.length).toFixed(1) : null;
      let trend = '';
      if(scored.length >= 2){ const d = scored[0] - scored[1]; trend = d === 0 ? '（最近一次与上一次持平）' : (d > 0 ? '（比上一次提高 ' + d + ' 分）' : '（比上一次低 ' + Math.abs(d) + ' 分）'); }
      statsEl.textContent = '共 ' + list.length + ' 篇' + (avg ? '，平均 ' + avg + ' 分' : '') + (scored.length ? '，最近一次 ' + scored[0] + ' 分' + trend : '');
      box.innerHTML = list.map(e => {
        const sc = essayScore(e);
        const d = e.created_at ? new Date(e.created_at) : null;
        const date = d ? (d.getMonth()+1) + '月' + d.getDate() + '日' : '';
        return `<div class="card" style="padding:18px"><div style="display:flex;justify-content:space-between;gap:10px;flex-wrap:wrap"><b>${esc(e.title || '未命名作文')}</b><span class="pill">${esc(e.exam || '')}${sc !== null ? ' · ' + sc + ' 分' : ''}</span></div><div style="color:var(--muted);font-size:12px;margin-top:4px">${date}</div><details style="margin-top:10px"><summary style="cursor:pointer;color:var(--accent);font-size:12px;font-weight:700">查看批改原文</summary><div style="margin-top:10px;white-space:pre-wrap;font-size:13px;line-height:1.75;color:#5f544f">${esc(e.result || '')}</div></details><details style="margin-top:8px"><summary style="cursor:pointer;color:var(--muted);font-size:12px">查看作文原文</summary><div style="margin-top:10px;white-space:pre-wrap;font-size:13px;line-height:1.75;color:#5f544f">${esc(e.content || '')}</div></details></div>`;
      }).join('');
    }

    // ---------- 每日练习（化学 / 生物通用） ----------
    const practiceState = {'化学': {data:null, loading:false}, '生物': {data:null, loading:false}, '数学': {data:null, loading:false}, '物理': {data:null, loading:false}};

    function pDom(subject){
      const p = subject === '化学' ? 'chem' : subject === '生物' ? 'bio' : subject === '数学' ? 'math' : 'physics';
      return {chapter:p+'Chapter', count:p+'CountNow', questions:p+'Questions', note:p+'ProgressNote'};
    }

    function ensurePracticeView(subject, name){
      const st = practiceState[subject];
      renderPracticeHistory(subject);
      if(st.data || st.loading) return;
      syncPracticeControls(subject);
      const d = pDom(subject);
      const noteEl = document.getElementById(d.note), boxEl = document.getElementById(d.questions);
      if(noteEl) noteEl.textContent = (subject === '数学' || subject === '物理') ? '选好难度后点「开始」，题目才会出现。' : '准备好后点击「开始练习」，题目才会生成。';
      if(boxEl) boxEl.innerHTML = '';
    }

    function pCount(subject){
      if(subject === '数学' || subject === '物理') return 1;
      const key = subject === '化学' ? 'chem_daily_count' : 'bio_daily_count';
      return Math.max(1, Math.min(15, Number((profile.settings || {})[key] || 5)));
    }

    function pChapterSaved(subject){
      if(subject === '数学') return (profile.settings || {}).math_chapter || '3星';
      if(subject === '物理') return (profile.settings || {}).physics_chapter || '3星';
      const key = subject === '化学' ? 'chem_chapter' : 'bio_chapter';
      return (profile.settings || {})[key] || '全随机';
    }

    function syncPracticeControls(subject){
      const d = pDom(subject);
      const ch = document.getElementById(d.chapter), ct = document.getElementById(d.count);
      if(ch) ch.value = pChapterSaved(subject);
      if(ct && subject !== '数学' && subject !== '物理') ct.value = pCount(subject);
    }
    async function startPractice(subject){ if(practiceState[subject].loading)return; await loadPractice(subject); }

    async function loadPractice(subject){
      const st = practiceState[subject];
      if(st.loading) return;
      st.loading = true;
      const d = pDom(subject);
      const chapterEl = document.getElementById(d.chapter), countEl = document.getElementById(d.count);
      const chapter = (chapterEl && chapterEl.value) || pChapterSaved(subject);
      const count = Math.max(1, Math.min(15, Number((countEl && countEl.value) || pCount(subject))));
      const box = document.getElementById(d.questions);
      box.innerHTML = '<div class="card" style="padding:24px;color:var(--muted);font-size:13px">正在准备今天的' + subject + '题，可能要等十几秒…</div>';
      try {
        const res = await apiPost('/api/practice/today', {subject, count, chapter, new_group:true});
        const data = await res.json();
        if(!res.ok) throw new Error(data.error || '出题失败');
        st.data = data.practice;
        updatePracticeRecord(data.practice);
        renderPractice(subject);
        const key = subject === '化学' ? 'chem_chapter' : subject === '生物' ? 'bio_chapter' : subject === '数学' ? 'math_chapter' : 'physics_chapter';
        if((profile.settings || {})[key] !== chapter){
          const settings = Object.assign({}, profile.settings || {}, {[key]: chapter});
          profile.settings = settings;
          try { await sb('profiles', {method:'PATCH', query:'id=eq.'+session.user.id, body:{settings}, prefer:'return:minimal'}); } catch(e){}
        }
      } catch(e){
        box.innerHTML = '<div class="card" style="padding:24px;color:#d75e47;font-size:13px">' + esc(e.message) + '</div>';
      } finally { st.loading = false; }
    }

    function renderPractice(subject){
      const d = pDom(subject), row = practiceState[subject].data;
      const box = document.getElementById(d.questions);
      const qs = (row && row.questions) || [];
      const ans = (row && row.answers) || {};
      const answered = Object.keys(ans).length;
      document.getElementById(d.note).textContent = (row && row.chapter ? '章节：' + row.chapter + '　' : '') + (row && row.completed_at
        ? '今日已打卡完成，共 ' + qs.length + ' 题。'
        : '今日进度 ' + answered + ' / ' + qs.length + ' 题' + (answered < qs.length ? '，做完自动打卡。' : ''));
      if(!qs.length){ box.innerHTML = '<div class="card" style="padding:20px;color:var(--muted);font-size:13px">今天还没有题目，点「开始练习」。</div>'; return; }
      box.innerHTML = qs.map((q, i) => {
        const chosen = ans[i];
        const isDone = chosen !== undefined;
        const correct = isDone && chosen === q.answer;
        const opts = (q.options || []).map((text, oi) => {
          const letter = 'ABCD'[oi];
          let style = 'margin:8px 0;padding:12px 14px;border:1px solid var(--line);border-radius:12px;background:#fff;text-align:left;width:100%;color:var(--ink);font-size:13px;line-height:1.5;';
          if(isDone){
            if(letter === q.answer) style += 'border-color:var(--green);background:#eef8f2;';
            else if(letter === chosen) style += 'border-color:#e08572;background:#fff0ec;';
            else style += 'opacity:.55;';
          }
          return `<button style="${style}" ${isDone ? 'disabled' : ''} onclick="choosePracticeOption('${subject}',${i},'${letter}')">${esc(text)}</button>`;
        }).join('');
        const result = isDone ? `<div style="margin-top:10px;padding:12px 14px;border-radius:12px;background:${correct ? '#eef8f2' : '#fff6f0'};font-size:13px;line-height:1.7"><b style="color:${correct ? 'var(--green)' : '#d75e47'}">${correct ? '回答正确' : '回答错误，正确答案 ' + q.answer}</b><br>${esc(q.explanation || '')}<br><span style="color:var(--muted);font-size:12px">来源：${esc(q.source || 'AI生成')}　${(q.tags || []).map(esc).join(' · ')}</span><br><button class="ghost" style="margin-top:8px" onclick="openAskAiPractice('${subject}',${i})">AI 答疑</button></div>` : '';
        return `<div class="card" style="padding:20px;margin-bottom:14px"><div style="display:flex;justify-content:space-between;gap:10px;margin-bottom:8px"><span class="task-tag">${esc(q.category || '')}</span><span style="color:var(--muted);font-size:12px">第 ${i+1} 题</span></div><div style="font-weight:700;font-size:14px;line-height:1.7;margin-bottom:6px">${esc(q.question)}</div>${q.original_image&&q.original_image.startsWith('data:image/')?`<img style="max-width:100%;max-height:300px" src="${esc(q.original_image)}" alt="题目原图">`:''}${opts}${result}</div>`;
      }).join('');
    }

    async function choosePracticeOption(subject,i,letter){
      const original=practiceState[subject].data;
      if(!original)return;
      const id=original.id,key=id+':'+i;
      if(mutationPending.has(key))return;
      mutationPending.add(key);
      const next=(answerQueues.get(id)||Promise.resolve()).catch(()=>{}).then(async()=>{
        const res=await apiPost('/api/practice/answer',{practice_id:id,index:i,answer:letter});const d=await res.json();
        if(!res.ok)throw Error(d.error||'保存失败');
        if(practiceState[subject].data&&practiceState[subject].data.id===id){practiceState[subject].data=d.practice;renderPractice(subject);}
        updatePracticeRecord(d.practice);(d.warnings||[]).forEach(toast);if((d.warnings||[]).length)showErrorRetry(d.practice.id,i,letter,false);processPublications();
      });
      answerQueues.set(id,next);
      try{await next;}catch(e){toast('答案未保存，可再次选择。'+e.message);}finally{mutationPending.delete(key);if(answerQueues.get(id)===next)answerQueues.delete(id);}
    }
    async function savePracticeCount(subject){
      const inputId = subject === '化学' ? 'chemDailyCountInput' : 'bioDailyCountInput';
      const key = subject === '化学' ? 'chem_daily_count' : 'bio_daily_count';
      const value = Math.max(1, Math.min(15, Number(document.getElementById(inputId).value) || 5));
      const settings = Object.assign({}, profile.settings || {}, {[key]: value});
      try {
        await sb('profiles', {method:'PATCH', query:'id=eq.'+session.user.id, body:{settings}, prefer:'return:minimal'});
        profile.settings = settings;
        document.getElementById(subject === '化学' ? 'chemCountText' : 'bioCountText').textContent = value;
        closeModal(subject === '化学' ? 'chemSettingModal' : 'bioSettingModal');
        toast('每日' + subject + '题量已保存');
      } catch(e){ toast('保存失败：' + e.message); }
    }

    // ---------- 生物知识点背诵 ----------
    let reciteRow = null, reciteLoading = false, reciteRevealed = new Set();

    function ensureReciteChapters(){
      const src = document.getElementById('bioChapter'), dst = document.getElementById('reciteChapter');
      if(src && dst && !dst.options.length) dst.innerHTML = src.innerHTML;
    }

    function switchBioMode(mode){
      document.getElementById('bioQuizPanel').style.display = mode === 'quiz' ? 'block' : 'none';
      document.getElementById('bioRecitePanel').style.display = mode === 'recite' ? 'block' : 'none';
      document.getElementById('bioTabQuiz').classList.toggle('active', mode === 'quiz');
      document.getElementById('bioTabRecite').classList.toggle('active', mode === 'recite');
      if(mode === 'recite'){ensureReciteChapters();renderPracticeHistory('生物背诵');}
    }

    async function loadRecite(){
      if(reciteLoading) return;
      reciteLoading = true; reciteRevealed = new Set();
      ensureReciteChapters();
      const chapter = document.getElementById('reciteChapter').value || '全随机';
      const count = Math.max(20, Math.min(30, Number(document.getElementById('reciteCountNow').value) || 20));
      const box = document.getElementById('reciteList');
      box.innerHTML = '<div class="card" style="padding:24px;color:var(--muted);font-size:13px">正在整理知识点卡，可能要等十几秒…</div>';
      try {
        const res = await apiPost('/api/practice/today', {subject:'生物', mode:'recite', count, chapter, new_group:true});
        const data = await res.json();
        if(!res.ok) throw new Error(data.error || '生成失败');
        reciteRow = data.practice;
        reciteDrafts={};updatePracticeRecord(data.practice);
        renderRecite();
      } catch(e){ box.innerHTML = '<div class="card" style="padding:24px;color:#d75e47;font-size:13px">' + esc(e.message) + '</div>'; }
      finally { reciteLoading = false; }
    }

    function reciteNormalize(s){ return String(s||'').replace(/\s+/g,'').replace(/[，。；：、！？"'“”‘’（）()]/g,'').toLowerCase(); }

    function reciteCorrect(q, val){
      if(q.type === '判断') return val === q.answer;
      const accept = String(q.answer||'').split(/[\/／或；;，,]/).map(reciteNormalize).filter(Boolean);
      return accept.includes(reciteNormalize(val));
    }

    function renderRecite(){
      captureReciteDrafts();
      const box = document.getElementById('reciteList');
      const summary = document.getElementById('reciteSummary');
      const items = (reciteRow && reciteRow.questions) || [];
      const ans = (reciteRow && reciteRow.answers) || {};
      const done = Object.keys(ans).length;
      const finished = !!(reciteRow && reciteRow.completed_at);
      document.getElementById('reciteProgressNote').textContent = (reciteRow && reciteRow.chapter ? '章节：' + reciteRow.chapter + '　' : '') + (finished ? '今日背诵已打卡完成，共 ' + items.length + ' 题。' : '已答 ' + done + ' / ' + items.length + ' 题');
      if(!items.length){ box.innerHTML = '<div class="card" style="padding:20px;color:var(--muted);font-size:13px">还没有内容，点「开始背诵」。</div>'; summary.style.display='none'; return; }
      box.innerHTML = items.map((it, i) => {
        const chosen = ans[i];
        const isDone = chosen !== undefined;
        const type = it.type || '判断';
        const correct = isDone && reciteCorrect(it, chosen);
        let answerArea = '';
        if(!isDone){
          if(type === '填空'){
            answerArea = `<div style="display:flex;gap:8px;margin-top:12px"><input id="reciteInput${i}" value="${esc(reciteDrafts[i]||'')}" placeholder="填写答案" style="flex:1;padding:11px 12px;border:1px solid var(--line);border-radius:12px;outline:none" /><button class="primary" onclick="submitReciteFill(${i})">提交</button></div>`;
          } else {
            answerArea = `<div style="display:flex;gap:8px;margin-top:12px"><button class="know" style="flex:1;padding:10px;border-radius:12px;font-weight:700" onclick="chooseRecite(${i},'对')">对</button><button class="again" style="flex:1;padding:10px;border-radius:12px;font-weight:700" onclick="chooseRecite(${i},'错')">错</button></div>`;
          }
        } else {
          answerArea = `<div style="margin-top:10px;padding:12px 14px;border-radius:12px;background:${correct ? '#eef8f2' : '#fff6f0'};font-size:13px;line-height:1.7"><b style="color:${correct ? 'var(--green)' : '#d75e47'}">${correct ? '回答正确' : '回答错误，正确答案：' + esc(it.answer)}</b><br>${esc(it.explanation || '')}<br><span style="color:var(--muted);font-size:12px">来源：${esc(it.source || 'AI生成')}　${(it.tags || []).map(esc).join(' · ')}</span><br><button class="ghost" style="margin-top:8px" onclick="openAskAiRecite(${i})">AI 答疑</button></div>`;
        }
        return `<div class="card" style="padding:20px;margin-bottom:14px"><div style="display:flex;justify-content:space-between;gap:10px;margin-bottom:8px"><span class="task-tag">${esc(type)} · ${esc(it.topic || '知识点')}</span><span style="color:var(--muted);font-size:12px">第 ${i+1} 题</span></div><div style="font-weight:700;font-size:14px;line-height:1.7">${esc(it.statement || '')}</div>${answerArea}</div>`;
      }).join('');
      if(finished){
        const wrong = items.filter((q, i) => ans[i] !== undefined && !reciteCorrect(q, ans[i]));
        const topics = Array.from(new Set(wrong.map(w => (w.topic || '未分类') )));
        summary.style.display = 'block';
        summary.innerHTML = wrong.length
          ? `<div class="card" style="padding:20px;border-color:#f3dfd5;background:#fff8f4"><h3 style="margin:0 0 10px">需要复习的知识点</h3><p style="margin:0 0 10px;color:var(--muted);font-size:13px">错题 ${wrong.length} 道，涉及 ${topics.length} 个知识点：</p><div>${topics.map(t=>`<span class="pill" style="margin:0 6px 6px 0;display:inline-block">${esc(t)}</span>`).join('')}</div></div>`
          : `<div class="card" style="padding:20px;border-color:#dbeee3;background:#f1f7f4"><h3 style="margin:0 0 8px">全部答对</h3><p style="margin:0;color:var(--muted);font-size:13px">这一组知识点掌握得不错。</p></div>`;
      } else {
        summary.style.display = 'none';
      }
    }

    async function chooseRecite(i,value){
      if(!reciteRow)return;
      const id=reciteRow.id,key=id+':'+i;
      if(mutationPending.has(key))return;
      mutationPending.add(key);captureReciteDrafts();
      const next=(answerQueues.get(id)||Promise.resolve()).catch(()=>{}).then(async()=>{
        const res=await apiPost('/api/practice/answer',{practice_id:id,index:i,answer:value});const d=await res.json();
        if(!res.ok)throw Error(d.error||'保存失败');
        if(reciteRow&&reciteRow.id===id){captureReciteDrafts();reciteRow=d.practice;delete reciteDrafts[i];const old=document.getElementById('reciteInput'+i);if(old)old.remove();renderRecite();restoreReciteDrafts();}
        updatePracticeRecord(d.practice);(d.warnings||[]).forEach(toast);if((d.warnings||[]).length)showErrorRetry(d.practice.id,i,value,true);processPublications();
      });answerQueues.set(id,next);
      try{await next;}catch(e){toast('答案未保存，请重试。'+e.message);}finally{mutationPending.delete(key);if(answerQueues.get(id)===next)answerQueues.delete(id);}
    }
    function submitReciteFill(i){
      const el = document.getElementById('reciteInput' + i);
      const v = el ? el.value.trim() : '';
      if(!v){ toast('请先填写答案'); return; }
      chooseRecite(i, v);
    }

    // ---------- 英语单词 ----------
    function localDay(){ return businessDay(new Date()); }

    async function prepareTodayNewWords(){
      if(words.length && !Object.prototype.hasOwnProperty.call(words[0], 'introduced_on')) return;
      const today = localDay();
      const introduced = words.filter(w => w.introduced_on === today).length;
      const candidates = words.filter(w => w.state === 'new' && !w.introduced_on).slice(0, Math.max(0, dailyNewWords - introduced));
      for(const w of candidates){
        const patch = {introduced_on:today, due:new Date().toISOString()};
        try {
          await sb('words', {method:'PATCH', query:'id=eq.'+w.id, body:patch, prefer:'return=minimal'});
          Object.assign(w, patch);
        } catch(e) { return; }
      }
    }

    function dueWords() {
      const now = Date.now();
      const migrated = !words.length || Object.prototype.hasOwnProperty.call(words[0], 'introduced_on');
      return words.filter(w => (!migrated || w.introduced_on) && (!w.due || new Date(w.due).getTime() <= now));
    }

    function updateWordStats() {
      const due = dueWords().length;
      const todayNew = words.filter(w => w.introduced_on === localDay()).length;
      document.getElementById('reviewStat').textContent = due;
      document.getElementById('wordTotal').textContent = words.length;
      document.getElementById('wordDue').textContent = due;
      document.getElementById('wordNew').textContent = todayNew + ' / ' + dailyNewWords;const setting=document.getElementById('dailyWordsSettingText');if(setting)setting.textContent='当前设置为 '+dailyNewWords+' 个';
      document.getElementById('wordMastered').textContent = words.filter(w => w.state === 'mastered').length;
    }

    function showCurrentWord() {
      const due = dueWords();
      const w = due.length ? due[0] : null;
      document.getElementById('wordProgress').textContent = '今日复习 ' + reviewedToday + ' / ' + due.length;
      document.getElementById('wordText').textContent = w ? w.en : '暂无单词';
      document.getElementById('wordPhonetic').textContent = w ? (w.phonetic || '主动回忆中文含义') : '导入你的单词书开始学习';
      document.getElementById('wordAnswer').textContent = w ? w.zh : '';
      document.getElementById('wordAnswer').classList.add('hidden');
      document.getElementById('showAnswerBtn').textContent = '显示中文';
    }

    function showAnswer() {
      const a = document.getElementById('wordAnswer');
      a.classList.toggle('hidden');
      document.getElementById('showAnswerBtn').textContent = a.classList.contains('hidden') ? '显示中文' : '隐藏中文';
    }

    async function importWords() {
      const raw = document.getElementById('wordInput').value.trim();
      if(!raw){ toast('请先输入单词'); return; }
      const rows = [];
      raw.split(/\n+/).forEach(line => {
        const parts = line.split(/[,，\t]/);
        const en = parts[0].trim();
        const zh = (parts[1] || '待补充中文释义').trim();
        if(en && !words.some(w => w.en.toLowerCase() === en.toLowerCase()) && !rows.some(r => r.en.toLowerCase() === en.toLowerCase()))
          rows.push({en, zh, phonetic:'', state:'new', due:'2099-01-01T00:00:00.000Z', introduced_on:null});
      });
      if(!rows.length){ toast('没有可导入的新单词'); return; }
      try {
        const inserted = await sb('words', {method:'POST', body:rows, prefer:'return=representation'});
        words = words.concat(inserted);
        closeModal('wordModal'); document.getElementById('wordInput').value = '';
        await prepareTodayNewWords(); updateWordStats(); showCurrentWord(); toast('单词已导入，已安排今日学习');
      } catch(e){ toast('导入失败：' + e.message); }
    }

    async function rateWord(rating){
      const due=dueWords();const w=due.length?due[0]:null;
      if(!w||wordPending.has(w.id))return;
      wordPending.add(w.id);
      try{
        const res=await apiPost('/api/words/review',{word_id:w.id,rating,version:w.review_version||0});const d=await res.json();
        if(!res.ok)throw Error(d.error||'保存失败');
        Object.assign(w,d.word);wordEvents.push({word_id:w.id,rating,reviewed_at:new Date().toISOString()});renderWordChart();reviewedToday++;currentWordIndex=0;updateWordStats();showCurrentWord();
      }catch(e){toast(e.message);}finally{wordPending.delete(w.id);}
    }
    let englishDailyChecked = false;
    let englishDailyKey = '';
    let selectedEssayPrompt = null;
    let reciteDrafts = {};
    let refreshPromise = null;
    const answerQueues = new Map();
    const wordPending = new Set();
    const mutationPending = new Set();
    let assignments = [];
    let wordEvents = [];
    const activeJobs = new Map();
    async function ensureDailyEnglish(){
      const key=session.user.id+':'+localDay();if(englishDailyKey===key)return;
      englishDailyKey=key;
      try{
        const res=await apiPost('/api/english/daily',{});const d=await res.json();if(!res.ok)throw Error(d.error||'每日表达推送失败');
        expressions=await sb('english_expressions',{query:'select=*&order=created_at.desc'});renderExpressions();englishDailyChecked=true;
      }catch(e){englishDailyKey='';englishDailyChecked=false;toast(e.message+'，再次进入可重试');}
    }
    async function submitExpression(){
      const english=document.getElementById('expressionEnglish').value.trim();
      if(!english){ toast('请填写英文内容'); return; }
      const body={kind:document.getElementById('expressionKind').value, english, chinese:document.getElementById('expressionChinese').value.trim(), note:document.getElementById('expressionNote').value.trim()};
      try{
        const rows=await sb('english_expressions',{method:'POST',body,prefer:'return=representation'});
        expressions.unshift(rows[0]); renderExpressions(); closeModal('expressionModal');
        document.getElementById('expressionEnglish').value=''; document.getElementById('expressionChinese').value=''; document.getElementById('expressionNote').value='';
        toast('表达已保存');
      }catch(e){toast('保存失败：'+e.message);}
    }

    function renderExpressions(){
      const el=document.getElementById('expressionList');
      if(!expressions.length){el.innerHTML='<div style="color:var(--muted);font-size:13px">还没有积累内容</div>';return;}
      el.innerHTML=expressions.map(x=>`<div style="padding:12px 13px;background:#fff8f4;border-radius:13px"><div style="display:flex;justify-content:space-between;gap:10px"><b>${esc(x.english)}</b><span class="pill">${esc(x.kind)}${x.source === '每日推送' ? ' · 每日推送' : ''}</span></div><div style="color:var(--muted);font-size:12px;margin-top:5px">${esc(x.chinese||'')}</div>${x.note?`<div style="color:#756762;font-size:12px;margin-top:5px">${esc(x.note)}</div>`:''}</div>`).join('');
    }

    async function saveWordSettings(){
      const value=Math.max(1,Math.min(30,Number(document.getElementById('dailyNewWordsInput').value)||2));
      const keep=Number(document.getElementById('wordKeepRate').value)||90;
      dailyNewWords=value;
      const settings=Object.assign({},profile.settings||{},{daily_new_words:value, keep_rate:keep});
      try{
        const rows=await sb('profiles',{method:'PATCH',query:'id=eq.'+session.user.id,body:{settings},prefer:'return=representation'});
        profile.settings=settings; await prepareTodayNewWords(); updateWordStats(); showCurrentWord(); closeModal('wordSettingModal'); toast('每日新词数已保存');
      }catch(e){toast('设置保存失败：'+e.message);}
    }

    // ---------- 试卷库 ----------
    function switchBankTab(tab){
      document.getElementById('bankDataPanel').style.display = tab === 'data' ? 'block' : 'none';
      document.getElementById('bankPapersPanel').style.display = tab === 'papers' ? 'block' : 'none';
      document.getElementById('bankTabData').classList.toggle('active', tab === 'data');
      document.getElementById('bankTabPapers').classList.toggle('active', tab === 'papers');
      if(tab === 'papers') renderPapers();
    }

    function renderPapers(){
      const subj = document.getElementById('paperSubject').value;
      const type = document.getElementById('paperType').value;
      const grade = document.getElementById('paperGrade').value;
      const yearSel = document.getElementById('paperYear');
      const curYear = yearSel.value;
      const years = Array.from(new Set(papers.map(p => p.year).filter(Boolean))).sort((a,b)=>b-a);
      yearSel.innerHTML = ['全部'].concat(years).map(y => `<option value="${y}">${y}</option>`).join('');
      if(curYear === '全部' || years.map(String).includes(curYear)) yearSel.value = curYear;
      const year = yearSel.value;
      const list = papers.filter(p => !p.deleted_at && (subj==='全部'||p.subject===subj) && (type==='全部'||p.exam_type===type) && (grade==='全部'||p.grade===grade) && (year==='全部'||String(p.year)===String(year)));
      const box = document.getElementById('paperList');
      if(!list.length){ box.innerHTML = '<div class="card" style="padding:24px;color:var(--muted);font-size:13px">还没有符合条件的试卷，点「收录试卷」加一条。</div>'; return; }
      box.innerHTML = list.map(p => `<div class="card" style="padding:18px"><div style="display:flex;justify-content:space-between;gap:10px;flex-wrap:wrap"><b>${esc(p.title)}</b><span class="pill">${esc(p.subject)} · ${esc(p.exam_type)} · ${esc(paperStatusNames[p.content_status]||'仅目录')}</span></div><div style="color:var(--muted);font-size:12px;margin-top:6px">${[p.grade, p.region, p.year].filter(Boolean).map(x=>esc(x)).join(' · ')}</div>${safeLink(p.file_url)?`<a href="${esc(safeLink(p.file_url))}" target="_blank" rel="noopener noreferrer">打开原卷</a>`:''}${safeLink(p.answer_url)?` <a href="${esc(safeLink(p.answer_url))}" target="_blank" rel="noopener noreferrer">打开答案</a>`:''}${['parsed','verified'].includes(p.content_status)?`<button class="ghost" onclick="openPaperQuestions(${p.id})">查看独立题目</button>`:''}${p.description ? `<p style="color:#6f635d;font-size:13px;margin:10px 0 0;line-height:1.7">${esc(p.description)}</p>` : ''}</div>`).join('');
    }

    async function submitPaper(){
      const title = document.getElementById('paperTitle').value.trim();
      if(!title){ toast('请填写试卷名称'); return; }
      const body = {file_url:safeLink(document.getElementById('paperFileUrl').value)||null,answer_url:safeLink(document.getElementById('paperAnswerUrl').value)||null,content_status:safeLink(document.getElementById('paperFileUrl').value)?'file':'catalog',title, subject:document.getElementById('paperSubjectIn').value, exam_type:document.getElementById('paperTypeIn').value, grade:document.getElementById('paperGradeIn').value, region:document.getElementById('paperRegion').value.trim(), year:Number(document.getElementById('paperYearIn').value)||null, description:document.getElementById('paperDesc').value.trim()};
      try {
        const rows = await sb('papers', {method:'POST', body, prefer:'return=representation'});
        papers.unshift(rows[0]); renderPapers(); closeModal('paperModal'); toast('试卷已收录');
        document.getElementById('paperTitle').value=''; document.getElementById('paperDesc').value=''; document.getElementById('paperRegion').value='';
      } catch(e){ toast('收录失败：' + e.message); }
    }

    ['paperSubject','paperType','paperGrade','paperYear'].forEach(id => { const el=document.getElementById(id); if(el) el.addEventListener('change', renderPapers); });

    // ---------- 公共题库 ----------
    function renderBanks() {
      const tb = document.getElementById('bankBody');
      if(!banks.length){
        tb.innerHTML = '<tr><td colspan="5" style="color:var(--muted);text-align:center;padding:30px">公共题库还是空的，点右上角「收录资料」添加第一条吧。</td></tr>';
        return;
      }
      tb.innerHTML = banks.map(b => `<tr><td><b>${esc(b.title)}</b><br><span style="color:var(--muted);font-size:12px">${esc(b.description||'')}</span></td><td>${esc(b.subject)}</td><td>${esc(b.kind)}</td><td>${esc(b.source)}</td><td><button class="ghost" onclick="addBankToPlan(${b.id})">加入计划</button></td></tr>`).join('');
    }

    async function addBankToPlan(id) {
      const b = banks.find(x => x.id === id);
      if(!b) return;
      try {
        const rows = await sb('tasks', {method:'POST', body:{title:'学习：' + b.title, subject:(b.subject || '综合').split(' ')[0], duration:'30 分钟'}, prefer:'return=representation'});
        tasks.push(rows[0]); renderTasks(); toast('已加入今日任务');
      } catch(e){ toast('操作失败：' + e.message); }
    }

    async function submitBank() {
      const title = document.getElementById('bankTitle').value.trim();
      if(!title){ toast('请填写资料名称'); return; }
      const body = {
        title,
        subject: document.getElementById('bankSubject').value,
        kind: document.getElementById('bankKind').value,
        description: document.getElementById('bankDesc').value.trim()
      };
      try {
        const rows = await sb('public_banks', {method:'POST', body, prefer:'return=representation'});
        banks.unshift(rows[0]); renderBanks(); closeModal('bankModal'); toast('已收录到公共题库');
        document.getElementById('bankTitle').value = ''; document.getElementById('bankDesc').value = '';
      } catch(e){ toast('收录失败：' + e.message); }
    }

    // ---------- 错题 ----------
    let errorFilter = '全部';
    let errorVariants = {};

    function setErrorFilter(subj){ errorFilter = subj; renderErrors(); }

    function renderErrors() {
      const grid = document.getElementById('errorGrid');
      const filterRow = document.getElementById('errorFilterRow');
      const subjectsAll = ['语文','数学','英语','物理','化学','生物'];
      filterRow.innerHTML = [['全部', errors.length]].concat(subjectsAll.map(x => [x, errors.filter(e => e.subject === x).length])).map(([name, n]) => `<button class="filter ${errorFilter === name ? 'active' : ''}" onclick="setErrorFilter('${name}')">${name} ${n}</button>`).join('');
      const list = (errorFilter === '全部' ? errors.slice() : errors.filter(e => e.subject === errorFilter)).sort((a,b)=>String(a.next_review||'0000').localeCompare(String(b.next_review||'0000')));
      if(!list.length){
        grid.innerHTML = '<div class="card error-card" style="grid-column:1/-1"><h3>还没有错题</h3><p>导入作业或试卷后，错题会出现在这里，只属于当前账号。</p></div>';
        return;
      }
      grid.innerHTML = list.map(e => {
        const v = errorVariants[e.id];
        let variantHtml = '';
        if(v && v.loading) variantHtml = '<div style="margin-top:10px;color:var(--muted);font-size:12px">正在生成变式题…</div>';
        else if(v && v.error) variantHtml = '<div style="margin-top:10px;color:#d75e47;font-size:12px">' + esc(v.error) + '</div>';
        else if(v) variantHtml = `<div style="margin-top:10px;padding:12px 14px;background:#f1f7f4;border-radius:12px;font-size:13px;line-height:1.7"><b>变式题</b><br>${esc(v.question)}<br><span style="color:var(--muted)">答案：${esc(v.answer || '')}</span><br>${esc(v.explanation || '')}<br><span style="color:var(--muted);font-size:12px">来源：${esc(v.source || 'AI生成')}</span></div>`;
        const analysis = e.analysis ? `<details style="margin-bottom:10px"><summary style="cursor:pointer;color:var(--accent);font-size:12px;font-weight:700">查看解析</summary><div style="margin-top:8px;color:var(--muted);font-size:13px;line-height:1.7">${esc(e.analysis)}</div></details>` : '';
        return `<div class="card error-card"><h3>${esc(e.subject)} · ${esc(e.title)}</h3><p>${esc(e.content || '')}</p>${analysis}<div class="error-meta">${(e.tags||[]).map(t=>`<span class="pill">${esc(t)}</span>`).join('')}<span class="pill">错误 ${e.wrong_count||1} 次</span>${e.next_review ? `<span class="pill">复习：${esc(e.next_review)}</span>` : '<span class="pill">待复习</span>'}</div><div style="display:flex;gap:8px;margin-top:12px;flex-wrap:wrap"><button class="ghost" onclick="markErrorReviewed(${e.id})">已复习</button><button class="ghost" onclick="requestVariant(${e.id})">变式题</button><button class="ghost" onclick="deleteError(${e.id})">删除</button></div>${variantHtml}</div>`;
      }).join('');
    }

    async function markErrorReviewed(id){
      const e=errors.find(x=>String(x.id)===String(id));if(!e)return;
      const success=(e.review_successes||0)+1;const due=new Date(Date.now()+[1,3,7,14,30][Math.min(success,4)]*86400000);
      const patch={review_successes:success,mastered:success>=4,next_review:businessDay(due)};
      try{await sb('errors',{method:'PATCH',query:'id=eq.'+id,body:patch,prefer:'return=minimal'});Object.assign(e,patch);renderErrors();toast('复习进度已保存');}catch(err){toast(err.message);}
    }
    async function requestVariant(id){
      errorVariants[id] = {loading:true};
      renderErrors();
      try {
        const res = await apiPost('/api/error/variant', {error_id:id});
        const data = await res.json();
        if(!res.ok) throw new Error(data.error || '生成失败');
        errorVariants[id] = data.variant;
        renderErrors();
      } catch(e){ errorVariants[id] = {error: e.message}; renderErrors(); }
    }

    async function deleteError(id){
      if(!confirm('确定删除这道错题吗？')) return;
      try {
        await sb('errors', {method:'DELETE', query:'id=eq.'+id, prefer:'return=minimal'});
        errors = errors.filter(x => String(x.id) !== String(id));
        renderErrors(); renderStats(); toast('已删除');
      } catch(e){ toast('删除失败：' + e.message); }
    }

    function renderAssignedTasks(){
      const el=document.getElementById('assignedTaskList');
      if(!el) return;
      if(accountRole !== 'student'){ el.innerHTML='<div style="color:var(--muted);font-size:13px">教师账号请在教师工作台布置和查看任务。</div>'; return; }
      if(!assignedTasks.length){ el.innerHTML='<div style="color:var(--muted);font-size:13px">暂时没有教师布置的任务。</div>'; return; }
      el.innerHTML=assignedTasks.map(t=>`<div style="padding:12px 0;border-bottom:1px solid var(--line);display:flex;justify-content:space-between;gap:10px;align-items:center"><div><b>${esc(t.title)}</b><br><span style="color:var(--muted);font-size:12px">${esc(t.subject)} · ${esc(t.status)}</span></div><button class="ghost" onclick="openAssignedTask(${t.id})">查看并作答</button></div>`).join('');
    }

    async function openAssignedTask(id){
      try{
        const res=await apiPost('/api/teacher-task/detail',{task_id:id}); const data=await res.json();
        if(!res.ok) throw new Error(data.error||'读取失败');
        currentAssignedTask=data; document.getElementById('studentTaskTitle').textContent=data.task.title;
        document.getElementById('studentTaskQuestions').innerHTML=data.questions.map((q,i)=>`<div style="padding:10px 0;border-bottom:1px solid var(--line);font-size:13px;line-height:1.7"><b>第${i+1}题</b> ${esc(q.stem)}<br><span style="color:var(--muted)">${(q.options||[]).map(esc).join('　')}</span></div>`).join('');
        const latest=(data.submissions||[])[0];document.getElementById('studentTaskAnswer').value=(sessionStorage.getItem('taskdraft:'+session.user.id+':'+id))||latest&&latest.answers&&latest.answers.text||''; document.getElementById('studentTaskResult').textContent=latest?JSON.stringify(latest.ai_result,null,2):''; openModal('studentTaskModal');
      }catch(e){toast(e.message);}
    }
    async function submitAssignedTask(){
      if(!currentAssignedTask) return;
      const answers=document.getElementById('studentTaskAnswer').value.trim();
      if(!answers){toast('请先填写答案');return;}
      const box=document.getElementById('studentTaskResult');box.textContent='正在批改，请稍等…';
      try{const res=await apiPost('/api/teacher-task/submit',{task_id:currentAssignedTask.task.id,answers});const data=await res.json();if(!res.ok)throw new Error(data.error||'批改失败');box.textContent=JSON.stringify(data.result,null,2);const task=assignedTasks.find(x=>x.id===currentAssignedTask.task.id);if(task)task.status='graded';renderAssignedTasks();toast((data.warnings||[]).join('；')||'提交完成');sessionStorage.removeItem('taskdraft:'+session.user.id+':'+currentAssignedTask.task.id);processPublications();}catch(e){box.textContent=e.message;}
    }

    let teacherImageData=null, teacherParsedQuestions=[];
    function teacherFilePicked(input){const f=input.files[0];if(!f)return;document.getElementById('teacherFileName').textContent='已选择：'+f.name;const r=new FileReader();r.onload=()=>{teacherImageData=r.result;const im=document.getElementById('teacherFilePreview');im.src=teacherImageData;im.style.display='block';};r.readAsDataURL(f);}
    async function parseTeacherFile(){if(!teacherImageData){toast('请先选择图片');return;}const box=document.getElementById('teacherParsedList');box.textContent='正在识别和拆题…';try{const res=await apiPost('/api/teacher/parse-image',{image:teacherImageData,subject:document.getElementById('teacherFileSubject').value});const d=await res.json();if(!res.ok)throw new Error(d.error||'解析失败');teacherParsedQuestions=d.questions||[];box.innerHTML=teacherParsedQuestions.map((q,i)=>`<label style="display:block;padding:9px 0;border-bottom:1px solid var(--line);font-size:13px"><input type="checkbox" id="parsedQ${i}" checked> ${esc(q.stem||'')}</label>`).join('')||'没有识别到题目';toast('解析完成，请确认后保存');}catch(e){box.textContent=e.message;}}
    async function saveParsedQuestions(){
      const selected=teacherParsedQuestions.filter((q,i)=>document.getElementById('parsedQ'+i)&&document.getElementById('parsedQ'+i).checked);
      if(!selected.length){toast('请选择题目');return;}
      const paper=teacherPapers.find(p=>p.id===currentTeacherPaperId);
      try{
        for(let i=0;i<selected.length;i++){
          const q=selected[i];await saveQuestion({body:{subject:currentTeacherSubject,paper_id:currentTeacherPaperId,stem:q.stem,question_type:q.options&&q.options.length?'选择题':'解答题',options:q.options||[],answer:q.answer||'',analysis:q.analysis||'',difficulty:q.difficulty||3,chapter:q.chapter||'',source_type:'教师上传',source_name:paper?paper.title:'教师上传原题',source_detail:paper?[paper.year,paper.region].filter(Boolean).join(' '):'',question_number:String(q.number||i+1),original_image:teacherImageData},prefer:'return=minimal'});
        }
        if(paper)await sb('papers',{method:'PATCH',query:'id=eq.'+paper.id,body:{content_status:'parsed'},prefer:'return=minimal'});
        closeModal('teacherFileModal');currentTeacherPaperId=null;await loadTeacherData();toast('已保存，原图和来源已保留');
      }catch(e){toast('保存未全部完成，请核对题库后重试 '+e.message);}
    }

    // ---------- 拍照导入 ----------
    function openHomeworkImport(subject){
      resetAssignmentModal();
      const sel=document.getElementById('importSubject');
      if(sel) sel.value=subject;
      openModal('importModal');
    }

    function essayPhotoPicked(input){
      const f=input.files[0]; if(!f) return;
      const status=document.getElementById('essayPhotoStatus');
      status.textContent='正在识别…';
      const reader=new FileReader();
      reader.onload=async ()=>{
        try{
          const res=await apiPost('/api/ocr',{image:reader.result, mode:'essay'});
          const data=await res.json();
          if(!res.ok) throw new Error(data.error||'识别失败');
          const box=document.getElementById('essayText');
          box.value = box.value.trim() ? (box.value.trim()+ '\n' + (data.text||'')) : (data.text||'');
          status.textContent='已识别，已填入正文';
        }catch(e){ status.textContent='识别失败：'+e.message; }
      };
      reader.readAsDataURL(f);
    }

    function wordPhotoPicked(input){
      const f=input.files[0]; if(!f) return;
      const status=document.getElementById('wordPhotoStatus');
      status.textContent='正在识别单词…';
      const reader=new FileReader();
      reader.onload=async ()=>{
        try{
          const res=await apiPost('/api/vocab/parse-image',{image:reader.result});
          const data=await res.json();
          if(!res.ok) throw new Error(data.error||'识别失败');
          const list=data.words||[];
          const text=list.map(w=>w.en + (w.zh?','+w.zh:'')).join('\n');
          const box=document.getElementById('wordInput');
          box.value = box.value.trim() ? (box.value.trim()+'\n'+text) : text;
          status.textContent='识别到 '+list.length+' 个单词，已填入下方，确认后点「导入并开始复习」';
        }catch(e){ status.textContent='识别失败：'+e.message; }
      };
      reader.readAsDataURL(f);
    }

    // ---------- AI 答疑 ----------
    let askAiContext = '', askAiMessages = [], askAiBusy = false;

    function buildAskContext(q, chosen){
      let ctx = '';
      if(q.question || q.statement) ctx += '题目：' + (q.question || q.statement) + '\n';
      if(q.options && q.options.length) ctx += '选项：' + q.options.join(' ') + '\n';
      if(q.answer) ctx += '正确答案：' + q.answer + '\n';
      if(q.explanation) ctx += '解析：' + q.explanation + '\n';
      if(chosen !== undefined && chosen !== null && chosen !== '') ctx += '我的作答：' + chosen;
      return ctx.trim();
    }

    function openAskAiWithContext(ctx){
      askAiContext = ctx;
      askAiMessages = [];
      document.getElementById('askAiContextBox').textContent = ctx;
      renderAskAiChat();
      document.getElementById('askAiInput').value = '';
      openModal('askAiModal');
    }

    function openAskAiPractice(subject, i){
      const row = practiceState[subject] && practiceState[subject].data;
      if(!row) return;
      const q = (row.questions || [])[i]; if(!q) return;
      const chosen = (row.answers || {})[i];
      openAskAiWithContext('科目：' + subject + '\n' + buildAskContext(q, chosen));
    }

    function openAskAiRecite(i){
      if(!reciteRow) return;
      const q = (reciteRow.questions || [])[i]; if(!q) return;
      const chosen = (reciteRow.answers || {})[i];
      openAskAiWithContext('科目：生物\n' + buildAskContext(q, chosen));
    }

    function renderAskAiChat(){
      const box = document.getElementById('askAiChat');
      if(!askAiMessages.length){ box.innerHTML = '<div style="color:var(--muted);font-size:13px">可以问：为什么选这个？这一步怎么想？还有类似的题吗？</div>'; return; }
      box.innerHTML = askAiMessages.map(m => `<div style="align-self:${m.role === 'user' ? 'flex-end' : 'flex-start'};max-width:88%;padding:9px 12px;border-radius:12px;font-size:13px;line-height:1.7;white-space:pre-wrap;background:${m.role === 'user' ? '#ffe9df' : '#f1f7f4'};color:#3b332f">${esc(m.content)}</div>`).join('');
      box.scrollTop = box.scrollHeight;
    }

    async function sendAskAi(){
      const input = document.getElementById('askAiInput');
      const text = input.value.trim();
      if(!text || askAiBusy) return;
      input.value = '';
      askAiMessages.push({role:'user', content:text});
      renderAskAiChat();
      askAiBusy = true;
      const box = document.getElementById('askAiChat');
      const pending = document.createElement('div');
      pending.style.cssText = 'align-self:flex-start;font-size:12px;color:var(--muted)';
      pending.textContent = 'AI 正在思考…';
      box.appendChild(pending);
      try {
        const res = await apiPost('/api/ask-ai', {question:text, context:askAiContext, history:askAiMessages.slice(0,-1)});
        const data = await res.json();
        if(!res.ok) throw new Error(data.error || '请求失败');
        askAiMessages.push({role:'assistant', content:data.answer});
      } catch(e){
        askAiMessages.push({role:'assistant', content:'出错了：' + e.message});
      } finally { askAiBusy = false; renderAskAiChat(); }
    }

    // ---------- 教师工作台 ----------
    async function loadTeacherData(){
      if(accountRole !== 'teacher') return;
      try {
        const me=await sb('teacher_profiles',{query:'id=eq.'+session.user.id+'&select=id,name,subject,status&limit=1'});
        const teacher=me&&me[0];
        if(!teacher || teacher.status!=='approved') throw new Error('教师账号未审批或资料不存在');
        currentTeacherSubject=teacher.subject;
        document.getElementById('teacherIdentity').textContent=teacher.name+' · '+teacher.subject+'教师';
        document.getElementById('teacherSubjectPaperTitle').textContent=teacher.subject+'试卷库 / 题目';
        const qs=document.getElementById('questionSubject'); qs.value=teacher.subject; qs.disabled=true;
        const fs=document.getElementById('teacherFileSubject'); fs.value=teacher.subject; fs.disabled=true;
        teacherStudents=await sb('student_profiles',{query:'select=*&order=name.asc'});
        const qr=await apiPost('/api/teacher/questions',{}); const qd=await qr.json(); if(!qr.ok)throw Error(qd.error); teacherQuestions=qd.questions;
        teacherPapers=await sb('papers',{query:'deleted_at=is.null&select=*&subject=eq.'+encodeURIComponent(currentTeacherSubject)+'&order=year.desc'});
        teacherTasks=await sb('teacher_tasks',{query:'select=*&order=created_at.desc'});
        teacherSubmissions=await sb('task_submissions',{query:'select=*&order=submitted_at.desc'});
        teacherWork=await sb('assignments',{query:'select=*&order=created_at.desc'});
        const select=document.getElementById('teacherStudentSelect');
        select.innerHTML=teacherStudents.length?teacherStudents.map(x=>`<option value="${x.id}">${esc(x.name)} · ${esc(x.student_id)}</option>`).join(''):'<option value="">暂无学生</option>';
        renderTeacherQuestions(); renderTeacherPaperList(); renderTeacherTasks(); renderTeacherWork(); renderTeacherStudents();renderTeacherStudentSubmissions();
      } catch(e){ toast('教师数据读取失败：'+e.message); }
    }

    function openTeacherAddQuestion(){
      if(currentTeacherSubject === '语文'){ openModal('essayQuestionModal'); }
      else { openModal('questionModal'); }
    }

    let pickQuestion = null;
    function openStudentPicker(question, title){
      pickQuestion = question;
      const box = document.getElementById('studentPickList');
      box.innerHTML = teacherStudents.length ? teacherStudents.map(s => `<button class="ghost" onclick="assignToStudent('${s.id}')">${esc(s.name)} · ${esc(s.student_id)}</button>`).join('') : '<div style="color:var(--muted);font-size:13px">还没有学生名单</div>';
      document.getElementById('studentPickTitle').textContent = '把「' + title + '」布置给：';
      openModal('studentPickModal');
    }

    async function assignToStudent(studentId){
      if(!pickQuestion)return;
      try{const t=await assignQuestionIds(studentId,pickQuestion.title||(pickQuestion.stem||'作业').slice(0,30),'',[pickQuestion.id]);teacherTasks.unshift(t);renderTeacherTasks();toast('已布置');}catch(e){toast('布置失败 '+e.message);}
    }
    async function saveEssayQuestion(){
      const title = document.getElementById('eqTitle').value.trim();
      const prompt = document.getElementById('eqPrompt').value.trim();
      if(!title || !prompt){ toast('请填写作文题目和材料'); return; }
      const exam = document.getElementById('eqExam').value;
      const region = document.getElementById('eqRegion').value.trim();
      const year = Number(document.getElementById('eqYear').value) || null;
      try {
        await sb('essay_prompts', {method:'POST', body:{title, exam_type:exam, region, year, prompt, source:'教师导入'}, prefer:'return=representation'});
        const q = await saveQuestion({body:{subject:'语文', question_type:'作文', stem: title+'\n'+prompt, options:[], answer:'', analysis:'', chapter:'', source_type:'作文题', source_name: exam + (region ? ' ' + region : '') + (year ? ' ' + year : '')}, prefer:'return=representation'});
        teacherQuestions.unshift(q[0]); renderTeacherQuestions(); renderTeacherPaperList();
        closeModal('essayQuestionModal');
        openStudentPicker(q[0], title);
        toast('作文题已保存');
      } catch(e){ toast('保存失败：' + e.message); }
    }

    function renderTeacherQuestions(){
      const el=document.getElementById('teacherQuestionList');
      const list=teacherQuestions.filter(q=>q.subject===currentTeacherSubject);
      if(!list.length){ el.innerHTML='<div style="color:var(--muted);font-size:13px">本学科还没有已选题目，请从上方试卷库点「布置」，或新增/上传题目。</div>'; return; }
      el.innerHTML='<div style="font-size:12px;color:var(--muted);margin-bottom:8px">本学科任务题目选择</div>'+list.map(q=>`<label style="display:flex;gap:8px;align-items:flex-start;padding:9px 0;border-bottom:1px solid var(--line);font-size:13px"><input type="checkbox" value="${q.id}" onchange="toggleTeacherQuestion(${q.id},this.checked)" ${teacherSelectedQuestions.has(String(q.id))?'checked':''}><span><b>${esc(q.source_name||'题目')} · ${esc(q.chapter||'')}</b><br>${esc(q.stem).slice(0,120)}</span></label>`).join('');
    }

    function renderTeacherPaperList(){
      const el=document.getElementById('teacherPaperList');
      const validQuestions=teacherQuestions.filter(q=>q.subject===currentTeacherSubject);
      if(!teacherPapers.length && !validQuestions.length){el.innerHTML='<div class="card" style="padding:16px;color:var(--muted);font-size:13px">本学科试卷库暂时没有试卷或独立题目。教师上传解析或手动新增后，可在这里按题布置。</div>';return;}
      const paperCards=teacherPapers.map(p=>{
        const qs=validQuestions.filter(q=>String(q.paper_id)===String(p.id));
        return `<div class="card" style="padding:16px"><div style="display:flex;justify-content:space-between;gap:8px;align-items:center"><b>${esc(p.title)}</b><span class="pill">${esc(p.exam_type)} · ${esc(p.year||'')}</span></div><div style="color:var(--muted);font-size:12px;margin:5px 0">${esc(p.grade||'')} ${esc(p.region||'')}</div><button class="ghost" style="margin:6px 0" onclick="openPaperParse(${p.id})">上传试卷并 AI 拆题</button>${qs.length?qs.map(q=>singleQuestionRow(q)).join(''):'<div style="font-size:12px;color:var(--muted);margin-top:8px">这套试卷还没有拆分题目</div>'}</div>`;
      }).join('');
      const loose=validQuestions.filter(q=>!q.paper_id);
      el.innerHTML=paperCards+(loose.length?`<div class="card" style="padding:16px"><b>独立题目</b>${loose.map(q=>singleQuestionRow(q)).join('')}</div>`:'');
    }
    function openPaperParse(paperId){
      const paper=teacherPapers.find(p=>String(p.id)===String(paperId));
      if(!paper||paper.subject!==currentTeacherSubject){toast('只能解析本学科试卷');return;}
      currentTeacherPaperId=paper.id;
      document.getElementById('teacherFileSubject').value=currentTeacherSubject;
      openModal('paperParseIntroModal');
    }
    function confirmPaperParse(){
      closeModal('paperParseIntroModal');
      openModal('teacherFileModal');
    }
    function singleQuestionRow(q){return `<div style="display:flex;justify-content:space-between;align-items:flex-start;gap:8px;border-top:1px solid var(--line);padding:10px 0;font-size:13px"><div><span style="color:var(--muted)">${esc(q.question_type||'题目')} · ${esc(q.source_name||'')}</span><br>${esc(q.stem).slice(0,180)}</div><button class="primary" style="flex:none" onclick="openSingleQuestionAssign(${q.id})">布置</button></div>`;}
    function toggleTeacherQuestion(id, checked){const q=teacherQuestions.find(x=>String(x.id)===String(id));if(!q||q.subject!==currentTeacherSubject)return;const key=String(id);if(checked)teacherSelectedQuestions.add(key);else teacherSelectedQuestions.delete(key);}

    async function openSingleQuestionAssign(id){
      const q=teacherQuestions.find(x=>String(x.id)===String(id));if(!q||q.subject!==currentTeacherSubject){toast('只能布置本学科题目');return;}
      currentSingleQuestion=q;
      const select=document.getElementById('singleAssignStudent');select.innerHTML=teacherStudents.map(x=>`<option value="${x.id}">${esc(x.name)} · ${esc(x.student_id)}</option>`).join('')||'<option value="">暂无学生</option>';
      document.getElementById('singleAssignTitle').value=(q.source_name||currentTeacherSubject)+'练习';
      document.getElementById('singleQuestionPreview').textContent=q.stem;
      openModal('singleQuestionAssignModal');
    }
    async function submitSingleQuestionAssignment(){
      const q=currentSingleQuestion,student=document.getElementById('singleAssignStudent').value,title=document.getElementById('singleAssignTitle').value.trim();
      if(!q||!student||!title){toast('请检查题目、学生和名称');return;}
      try{const t=await assignQuestionIds(student,title,'',[q.id]);teacherTasks.unshift(t);renderTeacherTasks();closeModal('singleQuestionAssignModal');toast('已布置');}catch(e){toast(e.message);}
    }
    async function saveTeacherQuestion(){
      const stem=document.getElementById('questionStem').value.trim();
      if(!stem){toast('请填写题干');return;}
      const options=document.getElementById('questionOptions').value.split(/\n+/).map(x=>x.trim()).filter(Boolean);
      const body={difficulty:Number(document.getElementById('questionDifficulty').value),chapter:document.getElementById('questionChapter').value.trim(),subject:currentTeacherSubject,stem,options,answer:document.getElementById('questionAnswer').value.trim(),analysis:document.getElementById('questionAnalysis').value.trim(),source_type:document.getElementById('questionSourceType').value,source_name:document.getElementById('questionSourceType').value};
      try{const rows=await saveQuestion({body,prefer:'return=representation'});teacherQuestions.unshift(rows[0]);renderTeacherQuestions();renderTeacherPaperList();closeModal('questionModal');openStudentPicker(rows[0], (rows[0].stem||'这道题').slice(0,20));toast('题目已保存到'+currentTeacherSubject+'题库');}catch(e){toast('保存失败：'+e.message);}
    }

    async function assignTeacherTask(){
      const student=document.getElementById('teacherStudentSelect').value,title=document.getElementById('teacherTaskTitle').value.trim();
      const selected=teacherQuestions.filter(q=>teacherSelectedQuestions.has(String(q.id))&&q.subject===currentTeacherSubject);
      if(!student||!title||!selected.length){toast('请选择学生、题目并填写名称');return;}
      try{const t=await assignQuestionIds(student,title,document.getElementById('teacherTaskInstruction').value,selected.map(q=>q.id));teacherTasks.unshift(t);renderTeacherTasks();teacherSelectedQuestions.clear();renderTeacherQuestions();toast('任务已布置');}catch(e){toast(e.message);}
    }
    function renderTeacherTasks(){
      const el=document.getElementById('teacherTaskList');
      if(!teacherTasks.length){el.innerHTML='<div class="card" style="padding:22px;color:var(--muted);font-size:13px">还没有布置任务。</div>';return;}
      el.innerHTML=teacherTasks.filter(t=>t.subject===currentTeacherSubject).map(t=>{const st=teacherStudents.find(x=>x.id===t.student_id);const subs=teacherSubmissions.filter(x=>String(x.task_id)===String(t.id));return `<div class="card" style="padding:18px"><b>${esc(t.title)}</b><div style="color:var(--muted);font-size:12px;margin-top:6px">学生：${esc(st?st.name:t.student_id)} · 科目：${esc(t.subject)} · 状态：${esc(t.status)}</div><p style="font-size:13px;line-height:1.6">${esc(t.instruction||'')}</p><div style="font-size:13px"><b>学生提交与 AI 批改</b>${subs.length?subs.map(x=>`<details style="margin-top:8px"><summary style="cursor:pointer">${esc(x.status)} · ${x.score==null?'未评分':esc(x.score)+' 分'} · ${esc(x.submitted_at||'')}</summary><pre style="white-space:pre-wrap;font-size:12px">${esc(JSON.stringify(x.ai_result||{},null,2))}</pre></details>`).join(''):'<div style="color:var(--muted);margin-top:6px">暂无提交</div>'}</div></div>`}).join('')||'<div class="card" style="padding:22px;color:var(--muted);font-size:13px">本学科还没有布置任务。</div>';
    }

    function renderTeacherStudents(){
      const el=document.getElementById('teacherStudentList'); if(!el) return;
      if(!teacherStudents.length){ el.innerHTML='<div class="card" style="padding:16px;color:var(--muted);font-size:13px">还没有学生注册。</div>'; return; }
      el.innerHTML=teacherStudents.map(x=>`<div class="card" style="padding:14px"><b>${esc(x.name)}</b>　<span class="pill">学号 ${esc(x.student_id)}</span></div>`).join('');
    }

    function renderTeacherWork(){
      const el=document.getElementById('teacherWorkList'); if(!el)return;
      if(!teacherWork.length){el.innerHTML='<div class="card" style="padding:16px;color:var(--muted);font-size:13px">暂时没有学生提交的本学科作业。</div>';return;}
      el.innerHTML=teacherWork.filter(a=>a.subject===currentTeacherSubject).map(a=>{const st=teacherStudents.find(x=>x.id===a.user_id);return `<div class="card" style="padding:18px"><div style="display:flex;justify-content:space-between;gap:8px"><b>${esc(a.title||'学生作业')}</b><span class="pill">${esc(a.subject)} · ${esc(a.status||'')}</span></div><div style="color:var(--muted);font-size:12px;margin:5px 0">学生：${esc(st?st.name:a.user_id)} · ${esc(a.created_at||'')}</div><details style="margin-top:8px"><summary style="cursor:pointer">查看题目、AI解答和批改</summary><div style="white-space:pre-wrap;font-size:12px;line-height:1.6;margin-top:8px"><b>题目</b>\n${esc(a.question_text||'')}\n\n<b>AI参考解答</b>\n${esc(a.ai_solution||'')}\n\n<b>学生答案</b>\n${esc(a.user_answers||'')}\n\n<b>AI批改建议</b>\n${esc(a.grading_result||'')}</div></details></div>`}).join('')||'<div class="card" style="padding:16px;color:var(--muted);font-size:13px">暂时没有学生提交的本学科作业。</div>';
    }

    async function loadAdminTeachers(){
      const key=document.getElementById('adminKeyInput').value;
      const box=document.getElementById('adminTeacherList'); box.textContent='读取中…';
      try{const r=await fetch('/api/admin/teacher-requests',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({key})});const d=await r.json();if(!r.ok)throw new Error(d.error||'读取失败');box.innerHTML=(d.teachers||[]).map(t=>`<div style="padding:10px 0;border-bottom:1px solid var(--line);font-size:13px"><b>${esc(t.name)}</b> · ${esc(t.subject)} · ${esc(t.status)} ${t.status==='pending'?`<button class="ghost" onclick="approveTeacher('${t.id}')">批准</button>`:''}</div>`).join('')||'没有教师申请';}catch(e){box.textContent=e.message;}
    }
    async function approveTeacher(id){
      const key=document.getElementById('adminKeyInput').value;
      const r=await fetch('/api/admin/approve-teacher',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({key,teacher_id:id})});const d=await r.json();toast(r.ok?'教师已批准':(d.error||'批准失败'));if(r.ok)loadAdminTeachers();
    }

    // ---------- 学习统计 ----------
    function renderStats() {
      const el = document.getElementById('statBars');
      const colors = {'语文':'#cf8a78','数学':'#7399bd','英语':'#8f84b6','物理':'#6d9aaf','化学':'#73a78e','生物':'#d18c9b'};
      el.innerHTML = subjects.map(x => {
        const list = tasks.filter(t => t.subject === x.name && t.task_date===localDay());
        const done = list.filter(t => t.done).length;
        const v = list.length ? Math.round(done / list.length * 100) : 0;
        return `<div style="display:flex;align-items:center;gap:12px;margin:13px 0;font-size:13px"><span style="width:42px;color:var(--muted)">${x.name}</span><div class="progress" style="flex:1"><i style="width:${v}%;background:${colors[x.name]}"></i></div><b style="width:52px;text-align:right">${done}/${list.length}</b></div>`;
      }).join('');

      const ws = new Date(); const day = (ws.getDay() + 6) % 7; ws.setDate(ws.getDate() - day); ws.setHours(0,0,0,0);
      const wsStr = businessDay(ws);
      const weekTasks = tasks.filter(t => t.done && t.task_date && t.task_date >= wsStr);
      document.getElementById('weekDone').textContent = weekTasks.length;
      const days = new Set();
      weekTasks.forEach(t => days.add(String(t.task_date).slice(0,10)));
      practiceRows.forEach(r => { if(r.completed_at){ const d = businessDay(new Date(r.completed_at)); if(d >= wsStr) days.add(d); } });
      document.getElementById('statDays').textContent = days.size;

      let chemTotal = 0, chemCorrect = 0;
      practiceRows.filter(r => r.subject === '化学').forEach(r => {
        const qs = r.questions || [], ans = r.answers || {};
        Object.keys(ans).forEach(i => { const q = qs[i]; if(q && q.answer){ chemTotal++; if(ans[i] === q.answer) chemCorrect++; } });
      });
      document.getElementById('chemAcc').textContent = chemTotal ? Math.round(chemCorrect / chemTotal * 100) + '%' : '—';

      const mastered = words.filter(w => w.state === 'mastered').length;
      document.getElementById('wordKeep').textContent = words.length ? Math.round(mastered / words.length * 100) + '%' : '—';

      const td = document.getElementById('totalDone'); if(td) td.textContent = tasks.filter(t => t.done).length;
      document.getElementById('errorStat').textContent = errors.length;
    }

    function planKey(name){ return name === 'chem' ? 'chem_daily_enabled' : name === 'bio' ? 'bio_daily_enabled' : 'bio_recite_enabled'; }
    function planEnabled(name){ return (profile.settings || {})[planKey(name)] !== false; }

    function syncPlanToggles(){
      const map = {chem:'toggleChem', bio:'toggleBio', recite:'toggleRecite'};
      Object.keys(map).forEach(k => { const el = document.getElementById(map[k]); if(el) el.classList.toggle('on', planEnabled(k)); });
    }

    async function togglePlan(name){
      const previous=profile.settings||{};
      const settings = Object.assign({}, previous, {[planKey(name)]: !planEnabled(name)});
      profile.settings = settings;
      syncPlanToggles();
      try { await sb('profiles', {method:'PATCH', query:'id=eq.'+session.user.id, body:{settings}, prefer:'return:minimal'}); renderSubjects();toast('设置已更新'); }
      catch(e){profile.settings=previous;syncPlanToggles();renderSubjects();toast('保存失败 '+e.message);}
    }

    async function apiPost(path,body){
      const uid=session&&session.user.id;
      if(!uid)throw Error('请先登录');
      const send=async(url,payload)=>{
        const fire=()=>fetch(url,{method:'POST',headers:{'Content-Type':'application/json',Authorization:'Bearer '+session.access_token},body:JSON.stringify(payload)});
        let res=await fire();if(res.status===401){await refreshToken();res=await fire();}
        if(!session||session.user.id!==uid)throw Error('账号已变更');
        return res;
      };
      const heavy=['/api/essay','/api/ocr','/api/assignment/solve','/api/assignment/grade','/api/practice/today','/api/teacher-task/submit','/api/teacher/parse-image','/api/error/variant','/api/ask-ai','/api/vocab/parse-image','/api/english/daily','/api/publication/process'];
      if(!heavy.includes(path))return send(path,body);
      const encoded=JSON.stringify(body);let hash=2166136261;
      for(let i=0;i<encoded.length;i++){hash^=encoded.charCodeAt(i);hash=Math.imul(hash,16777619);}
      const storageKey='job:'+uid+':'+path+':'+(hash>>>0);
      if(activeJobs.has(storageKey))return (await activeJobs.get(storageKey)).clone();
      const work=(async()=>{
        let saved;try{saved=JSON.parse(sessionStorage.getItem(storageKey)||'null');}catch(e){}
        if(!saved){saved={request_id:newRequestId()};sessionStorage.setItem(storageKey,JSON.stringify(saved));}
        let job;
        if(!saved.job_id){
          const first=await send('/api/jobs',{endpoint:path,payload:body,request_id:saved.request_id});
          const d=await first.json();if(!first.ok){sessionStorage.removeItem(storageKey);return new Response(JSON.stringify(d),{status:first.status});}
          job=d.job;saved.job_id=job.id;sessionStorage.setItem(storageKey,JSON.stringify(saved));
        }
        const deadline=Date.now()+12*60000;
        while(Date.now()<deadline){
          const res=await send('/api/jobs/status',{job_id:saved.job_id});const d=await res.json();
          if(!res.ok)return new Response(JSON.stringify(d),{status:res.status});
          job=d.job;
          if(['succeeded','failed','cancelled'].includes(job.status)){
            sessionStorage.removeItem(storageKey);
            return new Response(JSON.stringify(job.result||{error:'任务已取消'}),{status:job.http_status||409,headers:{'Content-Type':'application/json'}});
          }
          await new Promise(resolve=>setTimeout(resolve,1200));
        }
        throw Error('任务仍在后台处理，再次点击可恢复查询，任务编号 '+saved.job_id);
      })();
      activeJobs.set(storageKey,work);
      try{return (await work).clone();}finally{activeJobs.delete(storageKey);}
    }
    // ---------- 作文 ----------
    async function submitEssay() {
      const text = document.getElementById('essayText').value.trim();
      const title = document.getElementById('essayTitle').value.trim();
      const exam = document.getElementById('essayExam').value;
      if(!text){ toast('请先粘贴作文正文'); return; }
      if(mutationPending.has('essay'))return;mutationPending.add('essay');
      const box = document.getElementById('essayResult');
      box.style.display = 'block'; box.textContent = '正在批改，请稍等…';
      try {
        const res = await apiPost('/api/essay', {text, title, exam, prompt_id:selectedEssayPrompt&&selectedEssayPrompt.id, prompt_text:document.getElementById('essayPromptText').value});
        const data = await res.json();
        if(!res.ok){ box.textContent = '批改失败：' + (data.error || '未知错误'); return; }
        box.textContent = data.result;
        try {
          const rows = await sb('essays', {method:'POST', body:{title, exam, content:text, result:data.result,score:data.score,rubric:data.rubric,prompt_text:data.prompt_text,prompt_id:selectedEssayPrompt&&selectedEssayPrompt.id,model_version:data.model_version}, prefer:'return=representation'});
          essays.unshift(rows[0]); renderEssayHistory();
        } catch(e){ toast('批改成功，但保存历史失败：' + e.message); return; }
        toast('批改完成，已存入历史记录');
      } catch(e){ box.textContent = '请求失败 '+e.message; } finally {mutationPending.delete('essay');}
    }

    // ---------- 杂项 ----------
    function openModal(id){
      if(id === 'importModal') resetAssignmentModal();
      if(id==='essayModal'&&!selectedEssayPrompt)document.getElementById('essayPromptText').value='';
      if(id === 'wordSettingModal'){ document.getElementById('dailyNewWordsInput').value = dailyNewWords; document.getElementById('wordKeepRate').value = String((profile.settings||{}).keep_rate || 90); }
      if(id === 'chemSettingModal') document.getElementById('chemDailyCountInput').value = pCount('化学');
      if(id === 'bioSettingModal') document.getElementById('bioDailyCountInput').value = pCount('生物');
      document.getElementById(id).classList.add('open');
    }
    function closeModal(id){ document.getElementById(id).classList.remove('open'); }
    function closeAndToast(id,msg){ closeModal(id); toast(msg); }
    let importImage = null;
    let currentAssignmentId = null;
    let lastAssignmentContext = '';

    function resetAssignmentModal(){
      importImage = null; currentAssignmentId = null;
      ['fileInput','assignmentTitle','importText','assignmentAnswers'].forEach(id => { const el=document.getElementById(id); if(el) el.value=''; });
      document.getElementById('fileName').textContent = '';
      document.getElementById('importPreview').style.display = 'none';
      document.getElementById('assignmentSolution').style.display = 'none';
      document.getElementById('assignmentGrade').style.display = 'none';
      document.getElementById('assignmentAnswers').style.display = 'none';
      document.getElementById('solveBtn').style.display = 'none';
      document.getElementById('gradeBtn').style.display = 'none';
      document.getElementById('importText').placeholder = '先识别题目，识别出的文字会出现在这里，可以修改';
    }

    function filePicked(input){
      const f = input.files[0];
      document.getElementById('fileName').textContent = f ? '已选择：' + f.name : '';
      if(!f) return;
      const reader = new FileReader();
      reader.onload = () => {
        importImage = reader.result;
        const img = document.getElementById('importPreview');
        img.src = importImage; img.style.display = 'block';
      };
      reader.readAsDataURL(f);
    }

    async function submitImport(){
      const textEl = document.getElementById('importText');
      const subject = document.getElementById('importSubject').value;
      if(!importImage && !textEl.value.trim()){ toast('请先选择题目图片，或直接填写题目'); return; }
      if(importImage && !textEl.value.trim()){
        textEl.placeholder = '正在识别，请稍等…';
        try {
          const res = await apiPost('/api/ocr', {image: importImage, subject});
          const data = await res.json();
          if(!res.ok){ toast('识别失败：' + (data.error || '未知错误')); return; }
          textEl.value = data.text || '';
          toast('识别完成，可以修改文字');
        } catch(e){ toast('请求失败：' + e.message); return; }
      }
      if(textEl.value.trim()) document.getElementById('solveBtn').style.display = 'inline-block';
    }

    async function solveAssignment(){
      const questionText = document.getElementById('importText').value.trim();
      const subject = document.getElementById('importSubject').value;
      const title = document.getElementById('assignmentTitle').value.trim() || '未命名作业';
      const kind = document.getElementById('assignmentKind').value;
      if(!questionText){ toast('请先识别或填写题目'); return; }
      const solutionBox = document.getElementById('assignmentSolution');
      solutionBox.style.display = 'block'; solutionBox.textContent = 'AI正在独立解题，请稍等…';
      try {
        const res = await apiPost('/api/assignment/solve', {question_text:questionText, subject, title, kind,original_image:importImage});
        const data = await res.json();
        if(!res.ok){ solutionBox.textContent='解题失败：'+(data.error||'未知错误'); return; }
        currentAssignmentId = data.assignment.id;
        installSolution(data.solution||'暂无参考解答');
        assignments.unshift(data.assignment);renderAssignmentHistory();
        document.getElementById('assignmentAnswers').style.display = 'block';
        document.getElementById('gradeBtn').style.display = 'inline-block';
        toast('AI参考解答完成，请先自己作答，再提交批改');
      } catch(e){ solutionBox.textContent='请求失败：'+e.message; }
    }

    function formatGrade(result, savedErrors){
      const lines = [];
      lines.push(result.summary || '批改完成');
      if(result.score !== undefined && result.score !== null) lines.push('估计得分：' + result.score);
      (result.question_results || []).forEach(item => {
        lines.push('第' + (item.number || '?') + '题：' + (item.correct ? '正确' : '错误') + '。' + (item.analysis || ''));
      });
      lines.push('已收入错题库：' + savedErrors + ' 题');
      return lines.join('\n');
    }

    async function gradeAssignment(){
      const answers = document.getElementById('assignmentAnswers').value.trim();
      const box = document.getElementById('assignmentGrade');
      if(!currentAssignmentId){ toast('请先让 AI 完成解题'); return; }
      if(!answers){ toast('请先填写你的答案'); return; }
      box.style.display = 'block'; box.textContent = '正在比对答案并整理错题，请稍等…';
      try {
        const res = await apiPost('/api/assignment/grade', {assignment_id:currentAssignmentId, user_answers:answers});
        const data = await res.json();
        if(!res.ok){ box.textContent='批改失败：'+(data.error||'未知错误'); return; }
        const gradeText = formatGrade(data.result || {}, data.saved_errors || 0);
        box.textContent = gradeText;
        lastAssignmentContext = '科目：'+document.getElementById('importSubject').value+'\n题目：'+document.getElementById('importText').value+'\n我的答案：'+answers+'\n批改结果：'+gradeText;
        const askBtn=document.createElement('button');
        askBtn.className='ghost'; askBtn.style.marginTop='10px'; askBtn.textContent='AI 答疑';
        askBtn.onclick=()=>openAskAiWithContext(lastAssignmentContext);
        box.appendChild(askBtn);
        try { errors = await sb('errors', {query:'select=*&order=created_at.desc'}); renderErrors(); renderStats(); } catch(e){}
        toast((data.warnings||[]).join('；')||'批改完成，错题已保存');processPublications();
      } catch(e){ box.textContent='请求失败：'+e.message; }
    }
    function toggleSetting(el){ el.classList.toggle('on'); renderSubjects();toast('设置已更新'); }

    async function exportData(){
      try{const res=await apiPost('/api/backup/export',{});const d=await res.json();if(!res.ok)throw Error(d.error);const blob=new Blob([JSON.stringify(d,null,2)],{type:'application/json'});const a=document.createElement('a');a.href=URL.createObjectURL(blob);a.download='studyflow-'+localDay()+'.json';a.click();setTimeout(()=>URL.revokeObjectURL(a.href),1000);toast('完整个人数据已导出');}catch(e){toast(e.message);}
    }
    function toast(msg){ const t = document.getElementById('toast'); t.textContent = msg; t.classList.add('show'); clearTimeout(window.toastTimer); window.toastTimer = setTimeout(() => t.classList.remove('show'), 2600); }


    async function saveQuestion(opts){const res=await apiPost('/api/teacher/save-question',{question:opts.body});const d=await res.json();if(!res.ok)throw Error(d.error);return [d.question];}

    function showErrorRetry(id,index,answer,recite){const parent=document.getElementById(recite?'reciteProgressNote':pDom(practiceRows.find(x=>x.id===id).subject).note);const button=document.createElement('button');button.className='ghost';button.textContent='补写第'+(index+1)+'题错题';button.onclick=()=>{if(recite)chooseRecite(index,answer);else choosePracticeOption(practiceRows.find(x=>x.id===id).subject,index,answer);};parent.append(button);}
    function newRequestId(){if(crypto.randomUUID)return crypto.randomUUID();const bytes=crypto.getRandomValues(new Uint8Array(16));bytes[6]=(bytes[6]&15)|64;bytes[8]=(bytes[8]&63)|128;const hex=[...bytes].map(x=>x.toString(16).padStart(2,'0')).join('');return hex.slice(0,8)+'-'+hex.slice(8,12)+'-'+hex.slice(12,16)+'-'+hex.slice(16,20)+'-'+hex.slice(20);}
    function businessDay(d){return new Intl.DateTimeFormat('sv-SE',{timeZone:'Asia/Shanghai',year:'numeric',month:'2-digit',day:'2-digit'}).format(d);}
    function captureReciteDrafts(){document.querySelectorAll('[id^="reciteInput"]').forEach(el=>{reciteDrafts[el.id.replace('reciteInput','')]=el.value;});}
    function restoreReciteDrafts(){Object.entries(reciteDrafts).forEach(([i,v])=>{const el=document.getElementById('reciteInput'+i);if(el)el.value=v;});}
    function updatePracticeRecord(row){const i=practiceRows.findIndex(x=>x.id===row.id);if(i<0)practiceRows.push(row);else practiceRows[i]=row;renderStats();renderTasks();renderSubjects();renderPracticeHistory(row.subject);}
    async function assignQuestionIds(student,title,instruction,ids){return sb('rpc/assign_questions',{method:'POST',body:{p_student:student,p_title:title,p_instruction:instruction,p_ids:ids}});}
    async function refreshLearningData(){try{await loadAll();renderStats();renderSubjects();renderTasks();renderErrors();renderAssignmentHistory();toast('已重新读取最新记录');}catch(e){toast('读取失败 '+e.message);}}
    function installSolution(solution){const box=document.getElementById('assignmentSolution');box.style.display='block';box.replaceChildren();const details=document.createElement('details'),summary=document.createElement('summary'),body=document.createElement('div');summary.textContent='主动查看 AI 参考解答';body.textContent=solution;details.append(summary,body);box.append(details);}
    function renderAssignmentHistory(){let el=document.getElementById('assignmentHistory');if(!el)return;el.innerHTML='<h3>我的作业记录</h3>'+(!assignments.length?'<p>暂无作业记录</p>':assignments.map(a=>`<button class="ghost" style="margin:4px" onclick="resumeAssignment(${a.id})">${esc(a.subject)} · ${esc(a.title)} · ${esc(a.status)}</button>`).join(''));}
    function resumeAssignment(id){const a=assignments.find(x=>x.id===id);if(!a)return;openModal('importModal');currentAssignmentId=a.id;document.getElementById('importSubject').value=a.subject;document.getElementById('assignmentTitle').value=a.title;document.getElementById('importText').value=a.question_text;document.getElementById('assignmentAnswers').value=a.draft_answers||a.user_answers||'';document.getElementById('assignmentAnswers').style.display='block';document.getElementById('gradeBtn').style.display='inline-block';if(a.ai_solution)installSolution(a.ai_solution);if(a.grading_result){const box=document.getElementById('assignmentGrade');box.style.display='block';try{box.textContent=formatGrade(JSON.parse(a.grading_result),0);}catch(e){box.textContent=a.grading_result;}}}
    let draftTimer;
    document.getElementById('assignmentAnswers').addEventListener('input',()=>{const id=currentAssignmentId,value=document.getElementById('assignmentAnswers').value;clearTimeout(draftTimer);draftTimer=setTimeout(async()=>{if(!id)return;try{await sb('assignments',{method:'PATCH',query:'id=eq.'+id,body:{draft_answers:value},prefer:'return=minimal'});const row=assignments.find(x=>x.id===id);if(row)row.draft_answers=value;}catch(e){toast('草稿未保存 '+e.message);}},600);});
    async function importBackup(input){const file=input.files[0];if(!file)return;try{if(file.size>12*1024*1024)throw Error('备份文件超过12MB');const data=JSON.parse(await file.text());const res=await apiPost('/api/backup/restore',{backup:data});const d=await res.json();if(!res.ok)throw Error(d.error);await refreshLearningData();toast('备份已合并，当前记录已保留');}catch(e){toast('恢复失败 '+e.message);}finally{input.value='';}}
    function safeLink(url){try{const u=new URL(url);return u.protocol==='https:'?u.href:'';}catch(e){return '';}}
    const paperStatusNames={catalog:'仅目录',file:'已有原卷',parsed:'已拆题',verified:'已校验'};
    async function openPaperQuestions(id){const res=await apiPost('/api/papers/questions',{paper_id:id});const d=await res.json();if(!res.ok){toast(d.error);return;}const box=document.getElementById('paperQuestionPreview');box.replaceChildren();for(const q of d.questions){const card=document.createElement('div');card.className='card';card.style.padding='16px';card.textContent=q.stem+'\n'+(q.options||[]).join('\n');if(q.question_image){const img=document.createElement('img');img.src=q.question_image;img.style.maxWidth='100%';img.alt='题目配图';card.append(img);}box.append(card);}openModal('paperQuestionsModal');}
    window.addEventListener('online',()=>toast('网络已恢复，未保存的题目可以重新提交'));
    setInterval(()=>{if(session){prepareTodayNewWords().then(()=>{updateWordStats();}).catch(()=>{});if(document.getElementById('vocab').classList.contains('active'))ensureDailyEnglish();}},60000);

    async function processPublications(){try{await apiPost('/api/publication/process',{});}catch(e){console.info('待审核题目可稍后处理');}}
    function renderTeacherStudentSubmissions(){const el=document.getElementById('teacherStudentSubmissions');if(!el)return;el.innerHTML='<h3>教师任务提交</h3>'+teacherTasks.map(t=>{const student=teacherStudents.find(x=>x.id===t.student_id);const subs=teacherSubmissions.filter(x=>x.task_id===t.id);return `<details class="card" style="padding:12px;margin:8px 0"><summary>${esc(student?student.name:'学生')} · ${esc(t.title)} · ${esc(t.status)}</summary>${subs.map(sub=>`<pre style="white-space:pre-wrap">${esc(sub.answers&&sub.answers.text||'')}\n${esc(JSON.stringify(sub.ai_result||{},null,2))}</pre>`).join('')||'<p>尚未提交</p>'}</details>`}).join('');}
    async function loadContentReview(){try{const res=await adminPost('/api/admin/content',{key:document.getElementById('adminKeyInput').value});const d=await res.json();if(!res.ok)throw Error(d.error);document.getElementById('contentReviewList').innerHTML=d.questions.map(q=>`<div class="card" style="padding:12px;margin-top:8px"><b>${esc(q.subject)}</b><p>${esc(q.stem)}</p><p>${(q.options||[]).map(esc).join(' · ')}</p><p>答案 ${esc(q.answer||'')} · ${esc(q.analysis||'')}</p><button class="primary" onclick="reviewContent(${q.id},'approve')">审核通过</button> <button class="ghost" onclick="reviewContent(${q.id},'reject')">退回</button></div>`).join('')||'<p>暂无待审题目</p>';}catch(e){toast(e.message);}}
    async function reviewContent(id,action){const res=await adminPost('/api/admin/content-action',{key:document.getElementById('adminKeyInput').value,id,table:'question_items',action});const d=await res.json();if(!res.ok){toast(d.error);return;}loadContentReview();}
    async function loadArchives(){try{const rows=await sb('learning_archives',{query:'select=*&order=id.desc'});const box=document.getElementById('archiveList');box.replaceChildren();for(const row of rows){const details=document.createElement('details'),summary=document.createElement('summary'),pre=document.createElement('pre');summary.textContent=row.kind+' · '+row.original_id;pre.style.whiteSpace='pre-wrap';pre.textContent=JSON.stringify(row.data,null,2);details.append(summary,pre);box.append(details);}}catch(e){toast(e.message);}}
    document.getElementById('studentTaskAnswer').addEventListener('input',()=>{if(currentAssignedTask&&session)sessionStorage.setItem('taskdraft:'+session.user.id+':'+currentAssignedTask.task.id,document.getElementById('studentTaskAnswer').value);});

    async function adminPost(path,body){return fetch(path,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)});}
    function renderWordChart(){const chart=document.getElementById('wordChart');if(!chart)return;const end=new Date();const counts=[];for(let i=6;i>=0;i--){const d=new Date(end.getTime()-i*86400000),key=businessDay(d);counts.push({label:key.slice(5),n:wordEvents.filter(e=>businessDay(new Date(e.reviewed_at))===key).length});}const maximum=Math.max(1,...counts.map(x=>x.n));chart.innerHTML=counts.map(x=>`<i class="bar" title="${esc(x.label)} ${x.n}次" style="height:${Math.max(2,x.n/maximum*100)}%"><small>${esc(x.label)}<br>${x.n}</small></i>`).join('');}
    function renderPracticeHistory(subject){const recite=subject==='生物背诵',d=recite?{note:'reciteProgressNote'}:pDom(subject);const note=document.getElementById(d.note);if(!note)return;let history=document.getElementById(d.note+'History');if(!history){history=document.createElement('details');history.id=d.note+'History';history.style.marginBottom='14px';note.after(history);}const rows=practiceRows.filter(r=>r.subject===subject).sort((a,b)=>String(b.created_at||'').localeCompare(String(a.created_at||'')));history.innerHTML='<summary>练习历史与继续作答（'+rows.length+'组）</summary>'+rows.map(r=>`<button class="ghost" style="margin:4px" onclick="resumePractice('${esc(subject)}',${r.id})">${esc(r.practice_date)} · ${esc(r.chapter||'全随机')} · ${r.completed_at?'已完成':'未完成'}</button>`).join('');}
    function resumePractice(subject,id){const row=practiceRows.find(x=>x.id===id);if(!row)return;if(subject==='生物背诵'){reciteRow=row;reciteDrafts={};switchBioMode('recite');renderRecite();}else{practiceState[subject].data=row;renderPractice(subject);}}
    (function(){
      try { session = JSON.parse(localStorage.getItem('studyflow_session') || 'null'); } catch(e){ session = null; }
      if(session) enterApp();
    })();

  