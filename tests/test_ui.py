"""用無頭 Edge / Chrome 操作網頁，驗證關係圖與底層路徑 (模擬的 Claude 與 Gemini，不花額度)。

  python tests/test_ui.py        找不到瀏覽器時會略過
"""
import contextlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest

import test_graph as graph
from test_graph import TMP, base, providers, server
from test_gemini import openai_codex

BROWSER = next((p for p in (
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    shutil.which("google-chrome"), shutil.which("chromium")) if p and os.path.exists(p)), None)

HELPERS = r"""
const R=[],ok=(n,v,x)=>R.push([n,!!v,String(x??'')]);
const W=async f=>{for(let i=0;i<4000&&!f();i++)await new Promise(r=>setTimeout(r,20))};
const node=id=>document.querySelector(`.gnode[data-id="${id}"]`),lanes=()=>[...document.querySelectorAll('.lane')];
// 固定區：主要 agent 與 Claude 的 agent 的位置和連線
const isFix=id=>id==='router'||!isExt(agentById(id));
const top_=()=>[...document.querySelectorAll('.gnode')].filter(n=>isFix(n.dataset.id)).map(n=>n.dataset.id+n.style.left+n.style.top).join()+[...document.querySelectorAll('.gedge')].filter(e=>isFix(e.dataset.id)).map(e=>e.firstChild.getAttribute('d')).join();
const tabs=()=>[...document.querySelectorAll('#gTabs button')],tab=t=>{tabs().find(b=>b.dataset.tab===t).click()};
const active=()=>tabs().find(b=>b.getAttribute('aria-selected')==='true')?.dataset.tab;
const go=x=>{inp.value=x;return send()};
"""
SCRIPT = r"""
await W(()=>GEM.configured&&node('cl')&&document.activeElement===inp);
const before=top_(),h0=$('#graphView').offsetHeight;
ok('沒有執行時不畫底層路徑',lanes().length===0&&tabs().length===0);
let p=go('PAIR 1');await W(()=>G.agents.gem==='done');
ok('同時執行時狀態各自獨立',G.agents.cl==='thinking'&&node('f1').classList.contains('dim')&&!node('slow'));
ok('分頁即時顯示狀態',tabs().map(b=>b.dataset.tab+':'+b.className).join()==='Claude:running,Gemini:done',tabs().map(b=>b.dataset.tab+':'+b.className));
const det=$('#gDetail');det.click();
ok('收起底層路徑，執行中用顏色提示',lanes().length===0&&tabs().length===0&&$('#graphView').offsetHeight===gBase&&det.className==='running'&&!det.hidden&&top_()===before,det.className);
await p;ok('收起時狀態仍會更新',det.className===''&&det.getAttribute('aria-expanded')==='false'&&JSON.parse(localStorage.cg_settings).graphDetail===false,det.className);
det.click();ok('點開',lanes().length===1&&det.getAttribute('aria-expanded')==='true');
ok('回覆分開顯示',document.querySelectorAll('.agsec').length===2);
ok('預設顯示第一個分頁',active()==='Claude'&&lanes().length===1&&lanes()[0].textContent.includes('沒有使用工具'));
{let sent;const of=window.fetch;window.fetch=(u,o)=>{if(u==='/api/chat')sent=JSON.parse(o.body);return of(u,o)};
 cur().messages[1].parts.push({kind:'text',text:'SUB',ag:'cl',parent:'x'});await go('PAIR 2');window.fetch=of;const h=sent.route_history;
 ok('中繼收得到上一輪各 agent 的回覆',h.length===1&&h[0].user==='PAIR 1'&&h[0].agents.find(a=>a.id==='cl').text==='CLAUDE-REPLY'&&h[0].agents.find(a=>a.id==='gem').text.includes('你好'),JSON.stringify(h));tab('Claude')}
tab('Gemini');ok('Gemini agent 的底層是 Gemini API',active()==='Gemini'&&lanes().length===1&&lanes()[0].textContent.includes('Gemini API'));

// 重播 Claude 開 subagent 的事件
const c=cur(),am={role:'assistant',parts:[],live:true},st={deltaMsgs:new Set(),tools:{}};
c.messages.push({role:'user',text:'sub'},am);runs.set(c.id,{runId:'x',ctrl:new AbortController(),chatId:c.id});renderChat();
const ev=d=>handle({type:'claude',agent:'cl',data:d},c,am,st),use=(id,name,input,parent)=>ev({type:'assistant',parent_tool_use_id:parent||null,message:{id:'m'+id,content:[{type:'tool_use',id,name,input}]}});
const res=(id,parent,err)=>ev({type:'user',parent_tool_use_id:parent||null,message:{content:[{type:'tool_result',tool_use_id:id,content:'r',is_error:!!err}]}});
const row=t=>[...document.querySelectorAll('.prow2')].find(x=>x.textContent.includes(t));
handle({type:'route',agents:[{id:'cl',name:'Cl',icon:''}]},c,am,st);
use('A','Agent',{subagent_type:'Explore',description:'找檔案'});use('B','Agent',{subagent_type:'Plan',description:'規劃'});
ev({type:'system',subtype:'task_started',tool_use_id:'B'});
use('a1','Read',{file_path:'x.py'},'A');res('a1','A');use('a2','Read',{file_path:'y.py'},'A');
use('A2','Agent',{subagent_type:'Nested',description:'第二層'},'A');use('n1','Grep',{pattern:'z'},'A2');
use('t1','Bash',{command:'python C:/p/tools/gemini.py ask q'});res('t1','',true);
ok('subagent 執行中',row('Explore').classList.contains('running'));
ok('同名工具合併計次',row('Read').textContent.includes('×2')&&row('Read').textContent.includes('y.py'));
ok('巢狀 subagent',row('Grep').closest('ul').parentElement.textContent.includes('Nested')&&row('Nested').closest('ul').parentElement.textContent.includes('Explore'));
ok('外部模型與失敗狀態',row('Gemini API').classList.contains('failed'));
ok('Claude 用工具呼叫 Gemini 不會多出分頁',tabs().map(b=>b.dataset.tab).join()==='Claude');
res('a2','A');res('n1','A2');res('A2','A');res('A');res('B');
ok('前景 subagent 完成',row('Explore').classList.contains('done'));
ok('背景 subagent 等通知才完成',row('Plan').classList.contains('running'));
ev({type:'system',subtype:'task_notification',tool_use_id:'B',status:'completed'});
ok('背景 subagent 收到通知後完成',row('Plan').classList.contains('done'));
ev({type:'assistant',parent_tool_use_id:'A',message:{id:'s',content:[{type:'text',text:'SUBTEXT'}]}});
ev({type:'assistant',message:{id:'z',content:[{type:'text',text:'MAINTEXT'}]}});
handle({type:'agent_exit',agent:'cl',code:0},c,am,st);am.live=false;runs.delete(c.id);await saveChat(c);renderChat();
const last=document.querySelector('#msgs > :last-child .as');
ok('subagent 內容收在它的工具裡',last.querySelector('.sublog').textContent.includes('SUBTEXT')&&[...last.children].filter(x=>x.tagName==='P').map(x=>x.textContent).join()==='MAINTEXT');
ok('上半部完全沒有移動',top_()===before);
ok('高度有上限，沒有撐出網頁捲軸',$('#graphView').offsetHeight>h0&&$('#graphView').offsetHeight<=h0+190+32+46&&document.documentElement.scrollHeight<=innerHeight,h0+'→'+$('#graphView').offsetHeight);
ok('路徑連到 agent',document.querySelectorAll('.pedge.done').length===1);
const key=$('#gPaths').textContent;store.chats=[];await refreshList();await openChat(store.chats.find(x=>x.id===c.id));
ok('重新載入後可重畫',$('#gPaths').textContent===key&&key.includes('Nested'));
$('#newChat').click();ok('新對話會清空',lanes().length===0&&$('#gDetail').hidden&&$('#graphView').offsetHeight===h0);
p=go('SLOW');await W(()=>G.agents.slow==='replying');await stop();await p;
ok('停止',document.querySelectorAll('.agsec.stopped').length===2&&!runs.size);
pickTarget('gem');await go('hi');ok('直接對話',active()==='Gemini'&&$('#msgs').textContent.includes('你好世界')&&lanes().length===1);
"""


@contextlib.contextmanager
def browser_profile():   # 瀏覽器剛結束時檔案可能還被鎖住，刪不掉就算了 (ignore_cleanup_errors 要 Python 3.10)
    path = tempfile.mkdtemp()
    try:
        yield path
    finally:
        shutil.rmtree(path, ignore_errors=True)


def run_page(script, timeout=60, shot=None, height=950, width=1300):
    """在網頁裡執行 script，回傳 [[名稱, 是否通過, 補充], ...]"""
    static, history = tempfile.mkdtemp(dir=TMP.name), tempfile.mkdtemp(dir=TMP.name)
    with open(os.path.join(server.BASE, "static", "index.html"), encoding="utf-8") as f:
        html = f.read()
    i = html.index("<script>")
    pre = ('<script>localStorage.setItem("cg_settings",\'{"mode":"graph","graphDetail":true}\');'
           'if(location.hash)localStorage.setItem("cg_current",location.hash.slice(1))</script>')
    post = ("<script>if(!location.hash)(async()=>{" + HELPERS + "try{" + script +
            "}catch(e){ok('例外',false,e.stack)}"
            "await apiJson('/api/chats/RESULT',{method:'PUT',body:JSON.stringify({messages:[],results:R,cur:store.current})})})()</script>")
    with open(os.path.join(static, "index.html"), "w", encoding="utf-8") as f:
        f.write((html[:i] + pre + html[i:]).replace("</body>", post + "</body>"))
    server.STATIC, server.HISTORY = static, history
    result = os.path.join(history, "RESULT.json")
    args = [BROWSER, "--headless", "--disable-gpu", "--no-first-run", "--window-size=%d,%d" % (width, height)]
    with browser_profile() as prof:
        proc = subprocess.Popen(args + ["--user-data-dir=" + prof, "--remote-debugging-port=0", base.GUI + "/"],
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=os.name != "nt")
        t0 = time.time()
        while not os.path.exists(result) and time.time() - t0 < timeout:
            time.sleep(0.1)
        server.kill_tree(proc)
        proc.wait()
        if not os.path.exists(result):
            return [["網頁沒有回報結果", False, ""]]
        with open(result, encoding="utf-8") as f:
            data = json.load(f)
        if shot:
            subprocess.run(args + ["--user-data-dir=" + prof + "2", "--virtual-time-budget=4000", "--screenshot=" + shot,
                                   base.GUI + "/#" + data["cur"]], capture_output=True, timeout=30)
            shutil.rmtree(prof + "2", ignore_errors=True)
    return data["results"]


# 真實的 agent 數量 (兩排) 加上很長的路徑：上半部不能位移，輸入框要看得到
EXTERNAL = r"""
await W(()=>GEM.configured&&node('coder')&&document.activeElement===inp);
const ids=()=>[...document.querySelectorAll('.gnode')].map(n=>n.dataset.id).join(),FIX='router,coder,writer,analyst,image,general';
const before=top_(),h0=$('#graphView').offsetHeight,edgeOn=id=>document.querySelector(`.gedge[data-id="${id}"]`).classList.contains('done');
ok('固定區只有五個 agent',ids()===FIX,ids());
ok('沒有＋外部按鈕',!$('#graphView').textContent.includes('外部')&&$('#graphView').offsetHeight===gBase);
pickTarget('gemini');ok('選了就成為對話對象',settings.graphTarget==='gemini'&&node('gemini').classList.contains('sel')&&!node('chatgpt')&&inp.placeholder.includes('Gemini'));
pickTarget('router');ok('沒送出就改回自動分派會收回',ids()===FIX);
pickTarget('gemini');
await go('hi');const c=cur();
ok('直接對話由 Gemini 回覆',$('#msgs').textContent.includes('你好世界')&&node('gemini').classList.contains('done')&&active()==='Gemini');
pickTarget('router');ok('用過就保留',!!node('gemini')&&node('gemini').classList.contains('done'));
node('gemini').click();ok('出現後可以點它直接對話',settings.graphTarget==='gemini');pickTarget('router');
const add=(id,parts=[])=>{c.messages.push({role:'user',text:'q'},{role:'assistant',parts:[{kind:'route',agent:id,agents:[{id,name:id,state:'done'}]},...parts]});renderChat()};
add('image',[{kind:'tool',id:'g1',ag:'image',name:'Bash',input:{command:'python C:/p/tools/gemini.py image x'},result:'r'}]);
ok('這一輪沒參與就不亮',node('gemini').classList.contains('idle')&&!edgeOn('gemini')&&node('image').classList.contains('done')&&edgeOn('image'));
ok('用工具呼叫 Gemini 算在 Claude 分頁',tabs().map(b=>b.dataset.tab).join()==='Claude'&&lanes()[0].textContent.includes('Gemini API'));
add('chatgpt',[{kind:'tool',id:'o1',ag:'chatgpt',name:'Bash',input:{command:'python C:/p/tools/openai_chat.py ask x'},result:'r'}]);
ok('ChatGPT 分支與分頁',node('chatgpt').classList.contains('done')&&edgeOn('chatgpt')&&!!node('gemini')&&tabs().map(b=>b.dataset.tab).join()==='ChatGPT'&&lanes()[0].textContent.includes('OpenAI API'));
ok('展開外部分支時固定區不動',top_()===before);
const nd=[...document.querySelectorAll('.gnode')].map(n=>n.getBoundingClientRect());
ok('節點沒有重疊',nd.every((a,i)=>nd.every((b,j)=>i===j||a.right<=b.left||b.right<=a.left||a.bottom<=b.top||b.bottom<=a.top)));
await saveChat(c);$('#newChat').click();
ok('開新對話時收回',ids()===FIX&&tabs().length===0&&$('#graphView').offsetHeight===h0&&top_()===before);
await openChat(c);ok('切回原對話會再出現',!!node('gemini')&&!!node('chatgpt'));
c.messages=[{role:'user',text:'q'},{role:'assistant',parts:[{kind:'route',agent:'image',agents:[{id:'image',name:'i',state:'done'}]},{kind:'tool',id:'g1',ag:'image',name:'Bash',input:{command:'python C:/p/tools/gemini.py image x'},result:'r'}]}];renderChat();
ok('只有圖片處理用 Gemini 時不顯示分支',ids()===FIX);
$('#newChat').click();pickTarget('chatgpt');$('#newChat').click();
ok('選了沒用，開新對話也收回',settings.graphTarget===''&&ids()===FIX);
openPanel('');
"""

# 內建的 agents.json 沒有 ChatGPT agent：以前分派給它的對話仍可打開，但不再畫出方塊
NO_GPT = r"""
await W(()=>GEM.configured&&node('coder')&&document.activeElement===inp);
ok('沒有 ChatGPT agent',!agentById('chatgpt')&&!!agentById('gemini')&&document.querySelectorAll('.glead').length===2);
settings.graphTarget='chatgpt';applySettings();ok('失效的對話對象回到自動分派',gTarget()===''&&node('router').classList.contains('sel'));
const run=(id,name,t)=>[{role:'user',text:'q'},{role:'assistant',parts:[{kind:'route',agent:id,name,agents:[{id,name,state:'done',provider:id==='gemini'?'gemini':'openai'}]},{kind:'text',ag:id,text:t}]}];
store.chats=[{id:'old',mode:'graph',title:'t',messages:run('chatgpt','ChatGPT','OLD-REPLY')}];store.current='old';renderChat();
ok('舊回覆還在，圖上沒有方塊',$('#msgs').textContent.includes('OLD-REPLY')&&$('#msgs').textContent.includes('ChatGPT')&&!node('chatgpt')&&lanes().length===0);
cur().messages.push(...run('gemini','Gemini','G'));renderChat();ok('Gemini 分支照常出現',!!node('gemini')&&!node('chatgpt')&&active()==='Gemini');
"""

# ChatGPT：設定面板的兩種授權方式、模型選單、對話
GPT_PAGE = r"""
await W(()=>GPT.mode&&document.activeElement===inp);
settings.mode='claude';const shown=()=>['#tools','#mcp'].filter(s=>$(s).offsetWidth).join();
openPanel('');ok('面板預設可全部關閉',shown()==='');
$('#toggleTools').click();ok('工具面板沒有 ChatGPT、Gemini',shown()==='#tools'&&!$('#tools #gptCard')&&!$('#tools #gemCard')&&!!$('#tools #pluginCard'),shown());
$('#toggleMcp').click();ok('MCP 面板有 ChatGPT、Gemini，並取代工具面板',shown()==='#mcp'&&$('#mcp #gptCard').offsetHeight>0&&$('#mcp #gemCard').offsetHeight>0,shown());
$('#closeMcp').click();ok('可關閉 MCP 面板',shown()==='');openPanel('tools');
const opts=()=>[...$('#gptModels').children].map(o=>o.value).join(),cli=v=>{$('#cli').value=v;$('#cli').onchange({target:$('#cli')})};
const vis=()=>[...$('#model').children].filter(g=>!g.hidden).map(g=>g.id).join(),clis=()=>[...$('#cli').options].map(o=>o.textContent+(o.disabled?'!':'')).join();
ok('CLI 模式預設是 Claude',$('#mode').selectedOptions[0].textContent==='CLI 模式'&&$('#cli').value==='Claude'&&vis()==='claudeModels'&&$('#modeChip').textContent.includes('Claude CLI'));
ok('GPT 還沒授權、Gemini 不能選',clis()==='Claude,GPT (Codex)（尚未設定 key）,Gemini（之後擴充）!',clis());
cli('ChatGPT');ok('還沒授權會打開 MCP 面板，CLI 不變',shown()==='#mcp'&&$('#cli').value==='Claude'&&!isGpt(settings.model));ok('游標移到 key 欄位',document.activeElement===$('#gptKey'));
$('#gptKey').value='bad-key-1234567890';$('#gptSave').click();await W(()=>$('#gptStatus').textContent.startsWith('⚠'));
ok('錯誤的 key 會提示',$('#gptStatus').textContent.includes('無效')&&!$('#gptKey').disabled);
$('#gptKey').value='good-key-1234567890';$('#gptSave').click();await W(()=>!GPT.problem);
ok('設定 key 後可選模型',opts()==='gpt:,gpt:gpt-6.1,gpt:gpt-5-codex'&&$('#gptKey').value===''&&!$('#gptRemove').hidden,opts());
$('#model').value='opus';$('#model').onchange();cli('ChatGPT');
ok('切到 GPT 只列 GPT 模型',$('#cli').value==='ChatGPT'&&settings.model==='gpt:'&&$('#model').value==='gpt:'&&vis()==='gptModels',vis());
$('#model').value='gpt:gpt-6.1';$('#model').onchange();
cli('Claude');ok('切回 Claude 記得原本的模型',settings.model==='opus'&&vis()==='claudeModels');
cli('ChatGPT');ok('再切到 GPT 也記得',settings.model==='gpt:gpt-6.1');
settings.mode='graph';applySettings();ok('圖形模式沒有 CLI 選單，只列 Claude 模型',$('#cliField').offsetWidth===0&&vis()==='claudeModels');
settings.mode='claude';applySettings();ok('回到 CLI 模式仍是 GPT',$('#cli').value==='ChatGPT');
ok('選了 GPT 仍可調整權限',$('#pmField').style.display===''&&$('#modeChip').textContent.includes('GPT CLI'));
await go('hi');const c=cur();await W(()=>$('#msgs').textContent.includes('GPT-REPLY'));
ok('回覆與工具顯示',$('#msgs').textContent.includes('GPT-REPLY')&&document.querySelectorAll('#msgs .tool').length===2&&!$('#msgs').textContent.includes('NOISE')&&!document.querySelector('#msgs .err'));
ok('記住 Codex 的 session',c.sessionId.startsWith('codex:')&&c.gpt==='gpt:gpt-6.1');
await go('/mcp');ok('GPT 的斜線指令在同一個對話執行',cur()===c&&document.querySelector('#msgs .term').textContent.includes('CODEX mcp list')&&c.sessionId.startsWith('codex:'));c.messages.splice(-2);
await go('again');ok('同一對話續聊',cur()===c&&c.messages.length===4);
await go('LIMIT');await W(()=>document.querySelector('#msgs .err'));ok('錯誤不會顯示 Claude 登入提示',document.querySelector('#msgs .err')&&!$('#msgs').textContent.includes('claude auth login'));
settings.model='';applySettings();ok('切回 Claude 會提示開新對話',inp.placeholder.includes('Claude 看不到'));
await openChat(c);ok('切回對話時模型跟著切',settings.model==='gpt:gpt-6.1'&&$('#cli').value==='ChatGPT');
const old={id:'oldgem',mode:'claude',title:'g',gemini:'gemini:gemini-3.8-flash',messages:[{role:'user',text:'q'},{role:'assistant',parts:[{kind:'text',text:'a'}]}]};store.chats.push(old);
await openChat(old);ok('以前的 Gemini 對話仍可打開',$('#cli').value==='Gemini'&&settings.model===old.gemini);
$('#newChat').click();ok('開新對話回到 Claude',$('#cli').value==='Claude'&&settings.model==='');await openChat(c);
const radio=v=>document.querySelector(`[name=gptMode][value=${v}]`);
radio('subscription').click();await W(()=>GPT.mode==='subscription');
ok('切到訂閱顯示登入',!$('#gptLogin').hidden&&$('#gptForm').style.display==='none'&&$('#gptStatus').textContent==='還沒有登入');
$('#gptLogin').click();await W(()=>GPT.login_url);
ok('登入中可取消並有備用連結',$('#gptLogin').textContent==='取消登入'&&$('#gptStatus a').href.startsWith('https://auth.openai.com/')&&radio('api').disabled);
$('#gptLogin').click();await W(()=>!GPT.logging_in);ok('取消登入',$('#gptStatus').textContent.includes('已取消登入')&&!radio('api').disabled,$('#gptStatus').textContent);
radio('api').click();await W(()=>GPT.mode==='api'&&!GPT.problem);ok('切回 API 不用重填 key',$('#gptStatus').textContent.startsWith('✓'));
ok('面板沒有橫向溢出',$('#gptCard').scrollWidth<=$('#gptCard').clientWidth+1);
"""

TALL = r"""
await W(()=>node('coder')&&document.activeElement===inp);const before=top_();   // 輸入框取得焦點 = 初始化完成
const c={id:'zz',mode:'graph',title:'t',messages:[{role:'user',text:'q'},{role:'assistant',parts:[
 {kind:'route',agent:'coder',agents:['coder','general','gemini'].map(id=>({id,name:id,state:'done'}))},
 ...Array.from({length:14},(_,i)=>({kind:'tool',id:'t'+i,ag:i%2?'coder':'general',name:'T'+i,input:{},result:''}))]}]};
store.chats=[c];store.current='zz';renderChat();await new Promise(r=>setTimeout(r,300));
ok('同一分頁的 agent 各有一欄',active()==='Claude'&&lanes().length===2&&document.querySelectorAll('.pedge').length===2);
ok('有用到的模型才有分頁',tabs().map(b=>b.dataset.tab).join()==='Claude,Gemini');
ok('上半部沒有移動',top_()===before);
ok('網頁沒有捲軸',document.documentElement.scrollHeight<=innerHeight,document.documentElement.scrollHeight+' / '+innerHeight);
ok('路徑區沒有橫向捲軸',$('#gPaths').offsetHeight===$('#gPaths').clientHeight);
ok('輸入框看得到',$('#composer').getBoundingClientRect().bottom<=innerHeight+1);
ok('對話區有空間',$('#scroll').offsetHeight>=75,$('#scroll').offsetHeight);
"""
# 審查標籤不能蓋到節點或「對話對象」字樣
REVIEW_LAYOUT = r"""
await W(()=>GEM.configured&&!GPT.problem&&node('coder')&&document.activeElement===inp);
const box=e=>e.getBoundingClientRect(),hit=(a,b)=>a.left<b.right&&b.left<a.right&&a.top<b.bottom&&b.top<a.bottom;
for(const id of ['router','coder','gemini','general']){
  pickTarget(id);
  const revs=[...document.querySelectorAll('.grev')].filter(e=>!e.hidden).map(box),s=box(document.querySelector('.gnode.sel'));
  const lab={left:s.left+40,right:s.right-40,top:s.top-22,bottom:s.top-8};
  const others=[...document.querySelectorAll('.gnode,.glead')].map(box).concat(lab);
  const heads=[...document.querySelectorAll('.glead,.gnode')].map(box);ok(id+' 節點沒有重疊',!heads.some((a,i)=>heads.some((b,j)=>i<j&&hit(a,b))));
  ok(id+' 標籤沒有重疊',revs.length===3&&!revs.some((r,i)=>others.some(o=>hit(r,o))||revs.some((q,j)=>i!==j&&hit(r,q))),revs.length);
}
pickTarget('router');
const rv=(id,ai,t)=>({kind:'tool',id,ag:'coder',name:'mcp__ai_discuss__ask_'+ai,input:{goal:'g'},result:t});
const c={id:'layout1',mode:'graph',title:'t',messages:[{role:'user',text:'q'},{role:'assistant',parts:[
  {kind:'route',agent:'coder',name:'程式開發',discuss:['ChatGPT','Gemini'],agents:[{id:'coder',name:'程式開發',state:'done'}]},rv('1','gpt','結論：需要修改'),rv('2','gemini','結論：同意')]}]};
await mutateChat(c,'PUT',c);store.chats=[c];store.current='layout1';renderChat();
for(const id of ['router','coder','image','gemini']){
  pickTarget(id);const b=box($('#gDetail')),s=box(node(id)),v=box($('#graphView'));
  ok(id+' 詳細圖示在對話對象旁且沒有重疊',b.width===18&&b.right<=v.right&&Math.abs(b.top-s.top)<30&&b.left>s.left&&![...document.querySelectorAll('.gnode,.glead,.grev:not([hidden])')].map(box).some(o=>hit(b,o)),[b.left,b.top,s.left,s.top]);
}
pickTarget('router');settings.graphDetail=false;applySettings();
ok('重新載入的對話顯示上次結論',node('coder').querySelector('.grev').title.includes('ChatGPT：上次：需要修改'),node('coder').querySelector('.grev').title);
"""
# 頂端工具列與輸入框下方的工具列：任何寬度都是一排
TOPBAR = r"""
await W(()=>GPT.mode&&MODELS.claude.length&&MODELS.gpt.length&&document.activeElement===inp);openPanel('');
const mb=$('#modelBtn'),mm=$('#modelMenu'),rows=()=>[...mm.querySelectorAll('button')].map(b=>b.innerText.replace(/\s*\n\s*/g,'|').trim()),press=k=>document.activeElement.dispatchEvent(new KeyboardEvent('keydown',{key:k,bubbles:true}));
ok('預設模型',mb.textContent==='預設模型 ▾',mb.textContent);
mb.click();ok('選單有版本與說明',!mm.hidden&&rows().length===4&&rows()[0].includes('建議值：Opus 9.1')&&rows()[1].includes('Opus 9.1')&&rows()[1].includes('opus')&&rows()[1].includes('適合複雜工作')&&rows()[2].includes('NEW-DESC')&&rows()[3].includes('更多版本（1）'),rows().join(' / '));
const mr=mm.getBoundingClientRect();ok('選單在畫面內，往上彈出',mr.top>=0&&mr.left>=0&&mr.right<=innerWidth&&mr.bottom<=mb.getBoundingClientRect().top);
press('ArrowDown');ok('方向鍵移動',document.activeElement.dataset.v==='opus');press('Escape');ok('Esc 關閉',mm.hidden&&document.activeElement===mb);
mb.click();mm.querySelector('[data-v=opus]').click();ok('選了就套用，圖上也顯示版本',mm.hidden&&settings.model==='opus'&&mb.textContent==='Opus 9.1 ▾'&&node('f1')===null&&document.querySelector('.glead[aria-checked=true] small').textContent.includes('Opus 9.1'));
mb.click();mm.querySelector('[data-act=more]').click();ok('可展開舊版本',!mm.hidden&&!!mm.querySelector('[data-v=claude-opus-8]'));
mm.querySelector('[data-v=claude-opus-8]').click();MODELS.claude=[];applySettings();ok('清單查不到時保留目前的選擇',settings.model==='claude-opus-8'&&$('#model').value==='claude-opus-8'&&curModel()==='claude-opus-8');
document.querySelector('.glead[data-lead=gpt]').click();mb.click();ok('GPT 也有名稱與說明',rows().some(x=>x.includes('GPT-6.1 Name')&&x.includes('能力最強'))&&rows()[0].includes('建議值：GPT-6.1 Name'),rows().join(' / '));
document.body.dispatchEvent(new PointerEvent('pointerdown',{bubbles:true}));ok('點外面關閉',mm.hidden);
GPT.models=[];applySettings();ok('訂閱模式用 Codex 的清單',[...$('#gptModels').children].map(o=>o.value).join()==='gpt:,gpt:gpt-6.1,gpt:gpt-x');settings.lead='';
settings.mode='claude';settings.pm='bypassPermissions';settings.model='opus';applySettings();
const m=$('#main'),t=$('#top');m.style.flex='none';
$('#cwd').value='D:/workspace/some/really/long/project/path/that/keeps/going/claude_gui';
for(const w of [1700,1340,1100,1000,800,640,380]){
  m.style.width=w+'px';await new Promise(r=>setTimeout(r,50));
  const mid=[...t.children].filter(e=>e.offsetWidth).map(e=>{const b=e.getBoundingClientRect();return (b.top+b.bottom)/2});
  ok(w+' 只有一排',Math.max(...mid)-Math.min(...mid)<3&&t.offsetHeight<60,t.offsetHeight);
  if(w>=640)ok(w+' 沒有超出',t.scrollWidth<=t.clientWidth,t.scrollWidth+' / '+t.clientWidth);
  const kids=[...t.children].filter(e=>e.offsetWidth).map(e=>e.getBoundingClientRect());
  ok(w+' 沒有重疊',kids.every((b,i)=>!i||b.left>=kids[i-1].right-1));
  const bar=$('#bar'),bk=[...bar.children].filter(e=>e.offsetWidth).map(e=>e.getBoundingClientRect());
  ok(w+' 模型選單在輸入框裡、模式按鈕右邊',bar.contains($('#modelBtn'))&&$('#modelBtn').offsetWidth>40&&$('#modelBtn').getBoundingClientRect().left>=$('#modeChip').getBoundingClientRect().right);
  ok(w+' 輸入框工具列沒有超出或重疊',bar.scrollWidth<=bar.clientWidth&&bk.every((b,i)=>!i||b.left>=bk[i-1].right-1),bar.scrollWidth+' / '+bar.clientWidth);
}
"""
# 下一步建議：預設關閉，開啟後顯示在輸入框，按 Tab 採用
SUGGEST = r"""
await W(()=>GEM.configured&&node('cl')&&document.activeElement===inp);
let n=0;const of=window.fetch;window.fetch=(u,o)=>{if(u==='/api/suggest')n++;return of(u,o)};
const TIP='幫我補上測試',tg=$('#tipToggle'),btn=$('#useTip'),tab_=()=>{const e=new KeyboardEvent('keydown',{key:'Tab',bubbles:true,cancelable:true});inp.dispatchEvent(e);return e.defaultPrevented};
await go('OLD 1');ok('預設關閉，不會多花用量',!tg.checked&&n===0&&btn.hidden&&!tab_());
tg.click();ok('開關會記住',JSON.parse(localStorage.cg_settings).suggest===true);
await go('OLD 2');await W(()=>inp.placeholder===TIP);const c=cur();
ok('顯示建議但沒有填入',n===1&&inp.value===''&&!btn.hidden&&$('#send').disabled);
inp.value='x';inp.dispatchEvent(new Event('input'));ok('自己輸入時 Tab 不會蓋掉',btn.hidden&&!tab_()&&inp.value==='x');
inp.value='';inp.dispatchEvent(new Event('input'));ok('清空後建議還在',!btn.hidden);
$('#newChat').click();ok('其他對話不顯示',inp.placeholder!==TIP&&btn.hidden);
await openChat(c);ok('切回來還在',inp.placeholder===TIP);
await go('OLD 2b');await W(()=>inp.placeholder===TIP);n=1;
$('#newChat').click();await go('OLD 2c');await W(()=>inp.placeholder===TIP);n=1;const c2=cur();await openChat(c);ok('每個對話各記一則建議',c2!==c&&tips.size===2&&tipText()===TIP);
ok('Tab 採用',tab_()&&inp.value===TIP&&btn.hidden&&!$('#send').disabled);
inp.value='';inp.dispatchEvent(new Event('input'));await go('QUOTA');ok('部分失敗不建議',n===1);
const slow=go('SLOW');await W(()=>G.agents.slow==='replying');await stop();await slow;
ok('停止不建議',n===1);
await go('OLD BROKEN');ok('建議失敗不影響回答',n===2&&btn.hidden&&!runs.size);
settings.mode='claude';
let release, payload;
window.fetch=(u,o)=>u==='/api/suggest'?new Promise(resolve=>{
  payload=JSON.parse(o.body);release=()=>resolve(new Response(JSON.stringify({text:TIP})));
}):of(u,o);
for(const model of ['', 'gpt:test', 'gemini:test']){
  const am={parts:[{kind:'text',text:'answer'},{kind:'text',parent:'child',text:'private'},{kind:'tool',text:'tool'}]};
  const chat={id:uid(),mode:'claude',messages:[am],gpt:isGpt(model)?model:'',gemini:isGem(model)?model:''};
  store.chats.push(chat); setCurrent(chat.id);settings.model=model;
  tips.clear();release=null;
  const work=suggestNext(chat,'question',am);
  ok(famOf(model)+' 只送當輪文字',!!release&&payload.user==='question'&&payload.reply==='answer');
  release();await work;ok('收到建議',tipText()===TIP);
  tips.clear();
  const late=suggestNext(chat,'question',am);
  setCurrent(null);release();await late;ok('切換後忽略延遲建議',!tips.size);
}
window.fetch=of;
tg.click();ok('關閉就消失',inp.placeholder!==TIP&&btn.hidden);
settings.mode='shell';applySettings();ok('Shell 模式沒有開關',$('#tipSw').offsetWidth===0);
"""

# AI 討論：開關、審查結果的顯示
DISCUSS = r"""
await W(()=>GEM.configured&&!GPT.problem&&document.activeElement===inp);openPanel('mcp');
const stt=()=>$('#discussStatus').textContent,tg=$('#discussToggle');
const who=()=>[...document.querySelectorAll('#discussWho input')].map(x=>x.value+(x.checked?'+':'-')+(x.disabled?'!':'')).join(),pick=v=>document.querySelector(`#discussWho input[value=${v}]`).click();
ok('預設全部參與',tg.checked&&who()==='gpt+,gemini+'&&stt()==='',who()+stt());
let sent;const of=window.fetch;window.fetch=(u,o)=>{if(u==='/api/chat')sent=JSON.parse(o.body);return of(u,o)};
await go('PAIR 1');ok('送出時帶上開關',JSON.stringify(sent.discuss)==='["gpt","gemini"]');
const ms=ai=>document.querySelector(`#discussWho select[data-ai=${ai}]`),mv=ai=>[...ms(ai).options].map(o=>o.value).join(),setM=(ai,v)=>{const s=ms(ai);s.focus();s.value=v;s.dispatchEvent(new Event('change',{bubbles:true}))};
ok('沒選就是預設',JSON.stringify(sent.discuss_models)==='{"gpt":"","gemini":""}',JSON.stringify(sent.discuss_models));
await W(()=>MODELS.claude.length&&ms('gemini').options.length>1);
ok('審查模型的選項',mv('gpt')===['',...gptNames()].join()&&gptNames().length>0&&mv('gemini')===['',...GEM.models].join(),mv('gpt')+' / '+mv('gemini'));
const mainModel=settings.model;setM('gemini','gemini-3.8-flash');setM('gpt',gptNames()[0]);
ok('分開記住，不影響主要 agent',JSON.parse(localStorage.cg_settings).reviewModel.gemini==='gemini-3.8-flash'&&reviewModel('gpt')===gptNames()[0]&&settings.model===mainModel&&!sent.model.includes('gemini'));
ok('重畫後保留焦點',document.activeElement===ms('gpt'));
await go('PAIR 1b');ok('送出選的模型',sent.discuss_models.gemini==='gemini-3.8-flash'&&sent.discuss_models.gpt===gptNames()[0],JSON.stringify(sent.discuss_models));
settings.reviewModel={gemini:'gone-flash'};applySettings();ok('不在清單也保留選擇',ms('gemini').value==='gone-flash');
ok('面板沒有橫向溢出',$('#mcp').scrollWidth<=$('#mcp').clientWidth&&ms('gpt').getBoundingClientRect().right<=$('#discussCard').getBoundingClientRect().right);
settings.model='gpt:';settings.lead='gpt';applySettings();ok('GPT 主導時可選 Claude 的模型',!ms('gpt')&&mv('claude')===['',...MODELS.claude.filter(x=>x.value).map(x=>x.value)].join(),ms('claude')&&mv('claude'));
settings.model=mainModel;settings.lead='';settings.reviewModel={};applySettings();
tg.click();ok('可以關閉',settings.discuss===false&&stt().startsWith('已關閉'));
await go('OLD 2');ok('關閉後不討論',sent.discuss===false);tg.click();
pick('gpt');ok('沒勾選時不能選模型',ms('gpt').disabled&&!ms('gemini').disabled);ok('可以取消某個 AI',who()==='gpt-,gemini+'&&JSON.parse(localStorage.cg_settings).discussOff.join()==='gpt',who());
await go('OLD 3');ok('只送出有勾選的 AI',JSON.stringify(sent.discuss)==='["gemini"]',JSON.stringify(sent.discuss));
pick('gemini');ok('全部取消時說明',stt().startsWith('⚠ 沒有選擇')&&discussOn().length===0,stt());pick('gpt');pick('gemini');
GPT.problem='尚未登入';applySettings();ok('還不能參與的 AI 停用並說明原因',!ms('gpt')&&who()==='gpt+!,gemini+'&&$('#discussWho').textContent.includes('尚未登入'),who());
const c={id:'rv',mode:'graph',title:'t',messages:[{role:'user',text:'q'}]},am={role:'assistant',parts:[],live:true},st={deltaMsgs:new Set(),tools:{}};
c.messages.push(am);store.chats=[c];store.current='rv';renderChat();
handle({type:'route',agents:[{id:'cl',name:'Cl',task:'t'}],reason:'r',discuss:['ChatGPT','Gemini']},c,am,st);
const ev=d=>handle({type:'claude',agent:'cl',data:d},c,am,st),ask=(id,ai)=>ev({type:'assistant',message:{id:'m'+id,content:[{type:'tool_use',id,name:'mcp__ai_discuss__ask_'+ai,input:{goal:'GOAL',proposal:'PLAN'}}]}});
const res=(id,text,bad)=>ev({type:'user',message:{content:[{type:'tool_result',tool_use_id:id,is_error:bad,content:[{type:'text',text}]}]}});
const cards=()=>[...document.querySelectorAll('#msgs details.review')],vd=()=>cards().map(x=>x.querySelector('.vd').textContent).join();
ask('a','gpt');ask('b','gemini');renderChat();
ok('分派列說明會討論',document.querySelector('#msgs .route').textContent.includes('ChatGPT、Gemini 討論'));
ok('審查中',vd()==='審查中,審查中',vd());
res('a','**結論：需要修改**\n\n- 問題<b>一</b>');res('b','額度用完',true);renderChat();
ok('顯示結論',vd()==='需要修改,無法參與',vd());
ok('意見用 Markdown 顯示且有跳脫',cards()[0].querySelector('li').textContent==='問題<b>一</b>'&&cards()[0].textContent.includes('PLAN'));
ask('d','gemini');res('d','結論：同意');renderChat();ok('同意',vd().endsWith('同意'));
ok('舊紀錄沒有模型就不顯示',!document.querySelector('.rmod'));am.parts[0].discuss_models={gpt:'',gemini:'gemini-3.8-flash'};renderChat();
ok('卡片標出模型',[...document.querySelectorAll('.rmod')].map(x=>x.textContent).join()==='預設模型,gemini-3.8-flash,gemini-3.8-flash',[...document.querySelectorAll('.rmod')].map(x=>x.textContent));
am.live=false;ask('e','gpt');renderChat();ok('停止後不會一直顯示審查中',vd().endsWith('已停止'),vd());

// 關係圖：會討論的 agent 下方列出審查者
agentById('cl').discuss=true;agentById('cl').provider='claude';GPT.problem='';store.current=null;applySettings();layoutGraph();
const rev=()=>node('cl').querySelector('.grev'),marks=()=>rev().hidden?'':[...rev().querySelectorAll('span')].map(x=>x.textContent+':'+x.className).join(),pos=top_(),gh=$('#graphView').offsetHeight;
ok('圖上列出審查者',marks()==='○ChatGPT:,○Gemini:'&&document.querySelectorAll('.grev').length===1,marks());
settings.reviewModel={gemini:'gemini-3.8-flash'};applySettings();ok('圖上的說明有目前選的模型',rev().title.includes('Gemini（gemini-3.8-flash）')&&rev().title.includes('ChatGPT（預設模型）'),rev().title);
pick('gpt');ok('圖上只列勾選的 AI',marks()==='○Gemini:',marks());pick('gpt');
tg.click();ok('關閉討論就隱藏，節點與高度不變',marks()===''&&top_()===pos&&$('#graphView').offsetHeight===gh);tg.click();
GPT.problem='尚未登入';applySettings();ok('只列出能參與的 AI',marks()==='○Gemini:',marks());GPT.problem='';applySettings();
const c2={id:'r2',mode:'graph',title:'t',messages:[]},play=(discuss,agents)=>{const m={role:'assistant',parts:[],live:true},s={deltaMsgs:new Set(),tools:{}};c2.messages=[m];
  runs.set('r2',{runId:'x',ctrl:new AbortController(),chatId:'r2'});renderChat();handle({type:'route',agents,discuss},c2,m,s);return d=>handle({type:'claude',agent:'cl',data:d},c2,m,s)};
store.chats=[c2];store.current='r2';
const edge=id=>document.querySelector(`.gedge[data-id="${id}"]`).getAttribute('class'),leadE=()=>document.querySelector('.gedge.lead.on').getAttribute('class'),leadN=x=>document.querySelector(`.glead[data-lead=${x}]`);
let e2=play([],[{id:'cl',name:'Cl'},{id:'gem',name:'Gem'}]);ok('同時分派的那一輪不討論，不顯示',marks()==='',marks());
e2=play(['ChatGPT','Gemini'],[{id:'cl',name:'Cl'}]);
const use2=(id,ai)=>e2({type:'assistant',message:{id:'m'+id,content:[{type:'tool_use',id,name:'mcp__ai_discuss__ask_'+ai,input:{}}]}}),res2=(id,text)=>e2({type:'user',message:{content:[{type:'tool_result',tool_use_id:id,content:text}]}});
use2('g','gpt');ok('圖上顯示審查中',marks()==='ChatGPT:run,○Gemini:',marks());
c2.messages[0].parts[0].discuss_models={gpt:'gpt-old'};drawReviews();ok('審查後看那一輪的模型',rev().title.includes('ChatGPT（gpt-old）')&&!rev().title.includes('3.8'),rev().title);
ok('審查時虛線轉動',rev().classList.contains('review')&&getComputedStyle(rev().querySelector('rect')).animationName==='march'&&!edge('cl').includes('dispatch'),edge('cl'));
res2('g','結論：需要修改');use2('h','gemini');res2('h','結論：同意');ok('圖上顯示結論',marks()==='✕ChatGPT:fix,✓Gemini:ok'&&!rev().textContent.includes('💬'),marks());
ok('結果傳回主要 agent',node('cl').querySelector('.gstat').textContent==='依審查結果修正'&&leadN('claude').className.includes('back')&&edge('cl').includes('back')&&leadE().includes('back'),edge('cl')+'/'+leadE());
e2({type:'assistant',message:{id:'mx',content:[{type:'text',text:'改好了'}]}});ok('傳回的動畫不會一閃而過',edge('cl').includes('back'));
await new Promise(r=>setTimeout(r,2700));ok('之後繼續執行',edge('cl').includes('dispatch')&&!leadN('claude').className.includes('back')&&leadE().includes('done'),edge('cl')+'/'+leadE());
use2('g2','gpt');ok('再次送審會重新顯示審查中',marks()==='ChatGPT:run,✓Gemini:ok'&&rev().title.includes('第 2 次審查中'),rev().title);
res2('g2','結論：同意');use2('h2','gemini');e2({type:'user',message:{content:[{type:'tool_result',tool_use_id:'h2',content:'未送審：Gemini 已經同意了',is_error:true}]}});
ok('顯示最新結論，被擋下的不會蓋掉',marks()==='✓ChatGPT:ok,✓Gemini:ok'&&rev().title.includes('同意（第 2 次審查）'),marks()+rev().title);
renderChat();ok('審查卡片標出第幾次',[...document.querySelectorAll('details.review')].map(x=>x.querySelector('.n').textContent.replace(/^\S+ /,'')+'/'+x.querySelector('.vd').textContent).join()==='ChatGPT 審查/需要修改,Gemini 審查/同意,ChatGPT 第 2 次審查/同意,Gemini 審查/未送審',[...document.querySelectorAll('details.review')].map(x=>x.querySelector('.n').textContent+x.querySelector('.vd').textContent));
use2('k','gpt');runs.delete('r2');graphFromChat();ok('停止後圖上不會一直審查中',marks()==='■ChatGPT:,✓Gemini:ok'&&rev().title.includes('已停止'),marks());
store.current=null;agentById('cl').follow=true;applySettings();
leadN('gpt').click();ok('可以改用 GPT 當主要 agent',curModel()==='gpt:'&&leadN('gpt').getAttribute('aria-checked')==='true'&&!$('#gptModels').hidden&&$('#claudeModels').hidden&&node('cl').querySelector('.gmod').textContent.startsWith('GPT'));
ok('GPT 主導時改成可選 Claude',who()==='claude+,gemini+'&&marks()==='○Claude:,○Gemini:',who()+marks());
ok('節點位置不變',top_()===pos&&!isExt(agentById('cl')));
settings.mode='claude';applySettings();ok('不影響 CLI 模式的模型',curModel()==='');settings.mode='graph';applySettings();
await go('OLD 9');ok('送出 GPT 模型與討論對象',sent.model==='gpt:'&&JSON.stringify(sent.discuss)==='["claude","gemini"]'&&cur().agentSessions['cl@gpt']?.startsWith('codex:'),JSON.stringify([sent.model,sent.discuss,cur().agentSessions]));
ok('底層路徑顯示在 ChatGPT',tabs().map(b=>b.dataset.tab).join()==='ChatGPT');
const pmv=()=>$('#pmLabel').textContent+':'+$('#pm').value+':'+[...$('#pm').options].filter(o=>!o.hidden).length,setPm=v=>{$('#pm').value=v;$('#pm').onchange()};
settings.pm='bypassPermissions';applySettings();ok('GPT 的權限分開，預設唯讀',pmv()==='GPT 權限:default:3'&&$('#pm').selectedOptions[0].textContent==='唯讀',pmv());
setPm('acceptEdits');await go('OLD 10');ok('送出各自的權限',sent.permission_mode==='acceptEdits'&&JSON.stringify(sent.permissions)==='{"claude":"bypassPermissions","gpt":"acceptEdits"}',JSON.stringify(sent.permissions));
leadN('claude').click();ok('切回 Claude 時權限跟著換',pmv()==='Claude 權限:bypassPermissions:4',pmv());
settings.mode='claude';settings.model='gpt:';applySettings();ok('CLI 模式也分開',pmv()==='GPT 權限:acceptEdits:3',pmv());
settings.model='';settings.mode='graph';settings.pm='default';leadN('gpt').click();
leadN('claude').click();ok('切回 Claude',curModel()===''&&who()==='gpt+,gemini+',who());
GPT.problem='尚未登入';applySettings();leadN('gpt').click();ok('GPT 還不能用時帶去設定',!leadGpt()&&settings.mcpOpen);GPT.problem='';applySettings();
ok('標籤沒有比節點寬太多',rev().offsetWidth<=172,rev().offsetWidth);
ok('面板沒有橫向溢出',$('#discussCard').scrollWidth<=$('#discussCard').clientWidth+1);
"""


# 用量面板跟著選的 AI 切換；查詢途中切換不會把別家的結果畫上去
USAGE_PAGE = r"""
await W(()=>GPT.mode&&!GPT.problem&&document.activeElement===inp);
const of=window.fetch;let hold=null;const asked=[],J=x=>new Response(JSON.stringify(x),{status:200});
window.fetch=(u,o)=>{if(!String(u).startsWith('/api/usage'))return of(u,o);asked.push(u);
  if(u.includes('ai=gpt'))return Promise.resolve(J({limits:[{label:'本週',percent:75,resets:'01/06 20:00',detail:''}],text:'RAW'}));
  return new Promise(r=>{hold=()=>r(J({limits:[{label:'Current session',percent:8,resets:'',detail:''}],text:'C'}))})};
USAGE={claude:{},gpt:{}};openPanel('tools');
const title=()=>$('#usageTitle').textContent,lead=x=>document.querySelector(`.glead[data-lead=${x}]`).click();
const bars=()=>[...document.querySelectorAll('#usageLimits .ulim')].map(x=>x.querySelector('span').textContent+x.querySelector('b').textContent).join();
ok('預設查 Claude',title()==='Claude 用量'&&asked.join()==='/api/usage?ai=claude',asked);
lead('gpt');await W(()=>bars());ok('選 GPT 就顯示 GPT 用量',title()==='GPT 用量'&&bars()==='本週75%',title()+bars());
hold();await W(()=>!USAGE.claude.busy);ok('Claude 較晚回來也不會蓋掉',title()==='GPT 用量'&&bars()==='本週75%',bars());
lead('claude');ok('切回 Claude 直接用查過的',title()==='Claude 用量'&&bars()==='目前工作階段 (5 小時)8%'&&asked.length===2,bars()+asked);
settings.mode='claude';settings.model='gpt:';applySettings();ok('CLI 模式也會切換',title()==='GPT 用量'&&bars()==='本週75%',bars());
await go('hi');ok('GPT 跑完會更新',asked.at(-1)==='/api/usage?ai=gpt&refresh=1',asked);
// 審核 AI 的剩餘用量
settings.mode='graph';settings.model='';GEM={configured:true,models:[]};USAGE={claude:{at:Date.now(),data:{limits:[]}},gpt:{}};asked.length=0;applySettings();
const rv=$('#reviewUsage'),rb=$('#usageReview'),main_=()=>$('#usageLimits').children.length;
ok('預設收起，不會多查',rv.hidden&&asked.length===0&&rb.nextElementSibling===$('#usageRefresh'),asked);
rb.click();await W(()=>rv.querySelector('b'));
ok('顯示審核 AI 的剩餘用量',!rv.hidden&&asked.join()==='/api/usage?ai=gpt'&&rv.querySelector('[data-ai=gpt] b').textContent==='剩餘 25%'&&title()==='Claude 用量'&&main_()===0,rv.textContent+asked);
ok('Gemini 說明查不到',rv.querySelector('[data-ai=gemini]').textContent.includes('沒有提供剩餘額度'));
ok('面板沒有橫向溢出',$('#usageCard').scrollWidth<=$('#usageCard').clientWidth);
settings.discussOff=['gpt'];applySettings();ok('只列有勾選的',!rv.querySelector('[data-ai=gpt]')&&!!rv.querySelector('[data-ai=gemini]'));
settings.discussOff=[];settings.discuss=false;applySettings();ok('討論關閉時說明',rv.textContent.includes('沒有審核 AI'));settings.discuss=true;
GPT.problem='尚未登入';applySettings();ok('不能用時顯示原因',rv.querySelector('[data-ai=gpt]').textContent.includes('尚未登入')&&!rv.querySelector('b'));GPT.problem='';
lead('gpt');ok('GPT 主導時審核 AI 是 Claude',title()==='GPT 用量'&&!!rv.querySelector('[data-ai=claude]')&&!rv.querySelector('[data-ai=gpt]'));
rb.click();ok('可以收起並記住',rv.hidden&&JSON.parse(localStorage.cg_settings).reviewUsage===false);
"""

# 每個對話各自記得主要 agent 與模型
PICKS = r"""
await W(()=>GEM.configured&&!GPT.problem&&node('cl')&&document.activeElement===inp);agentById('cl').follow=true;
const lead=x=>document.querySelector(`.glead[data-lead=${x}]`).click(),on=()=>document.querySelector('.glead[aria-checked=true]').dataset.lead;
const model=v=>{$('#model').value=v;$('#model').onchange()},now=()=>on()+'/'+curModel(),idle=()=>W(()=>!saveQueue.size);
const posts=[],of=window.fetch;window.fetch=(u,o)=>{if(String(u).endsWith('/meta'))posts.push(JSON.parse(o.body).pick);return of(u,o)};
lead('gpt');model('gpt:gpt-6.1');await go('OLD 1');const A=cur();
$('#newChat').click();lead('claude');model('opus');await go('OLD 2');const B=cur();
ok('兩個對話不同',A!==B&&now()==='claude/opus',now());
await openChat(A);ok('切回第一個仍是 GPT 與原本的模型',now()==='gpt/gpt:gpt-6.1'&&pmIsGpt(),now());
await openChat(B);ok('切回第二個仍是 Claude 與原本的模型',now()==='claude/opus',now());
// 沒有送出訊息，只換選擇也要記得
await openChat(A);model('gpt:gpt-5-codex');await openChat(B);lead('gpt');lead('claude');model('sonnet');await openChat(A);await idle();
ok('只換模型也記得',now()==='gpt/gpt:gpt-5-codex'&&posts.length>=2,now()+posts.length);
await openChat(B);ok('B 也記得',now()==='claude/sonnet',now());
// 等同重新整理：丟掉記憶體與瀏覽器設定，從伺服器重新讀取
await idle();store.chats=[];settings.lead='';settings.leadModel='';settings.model='haiku';await refreshList();
const a2=store.chats.find(x=>x.id===A.id),b2=store.chats.find(x=>x.id===B.id);ok('重新讀取的是新的物件',a2!==A&&!a2.messages);
await openChat(a2);ok('重新載入後 A 正確',now()==='gpt/gpt:gpt-5-codex',now());
await openChat(b2);ok('重新載入後 B 正確',now()==='claude/sonnet',now());
await openChat(a2);$('#newChat').click();ok('新對話沿用畫面上的選擇',now()==='gpt/gpt:gpt-5-codex',now());
// 執行中切換：背景的對話不受影響
await openChat(b2);const slow=go('SLOW');await W(()=>G.agents.slow==='replying');await openChat(a2);lead('claude');lead('gpt');await openChat(b2);
ok('執行中切走再切回',now()==='claude/sonnet'&&runs.has(b2.id),now());await stop();await slow;await idle();
ok('執行中換別的對話不會存錯',b2.pick.lead===''&&a2.pick.lead==='gpt'&&!unsaved.size);
// 以前的對話沒有 pick
const old=(id,provider)=>({id,mode:'graph',title:id,messages:[{role:'user',text:'q'},{role:'assistant',parts:[{kind:'route',agent:'cl',agents:[{id:'cl',name:'Cl',state:'done',provider}]}]}]});
const og=old('og','openai'),oc=old('oc','claude');store.chats.push(og,oc);
await openChat(og);ok('舊對話依執行紀錄判斷 GPT',on()==='gpt');await openChat(oc);ok('舊對話依執行紀錄判斷 Claude',on()==='claude');
// CLI 模式：同一家的不同模型也分開
$('#newChat').click();settings.mode='claude';settings.model='gpt:gpt-6.1';applySettings();await go('hi');const C=cur();
$('#newChat').click();model('gpt:gpt-5-codex');await go('hi');const D=cur();
await openChat(C);ok('CLI 模式的模型也分開',C!==D&&curModel()==='gpt:gpt-6.1',curModel());await openChat(D);ok('CLI 切回',curModel()==='gpt:gpt-5-codex',curModel());
settings.model='opus';keepPick(true);ok('換成另一家不會改到這個對話',D.pick.model==='gpt:gpt-5-codex');
await openChat(a2);ok('不同模式之間也正確',now()==='gpt/gpt:gpt-5-codex'&&settings.mode==='graph',now());
"""

# 多個對話同時執行；草稿與附件各自保留
PARALLEL = r"""
await W(()=>GEM.configured&&node('cl')&&document.activeElement===inp);
const type=x=>{inp.value=x;inp.dispatchEvent(new Event('input'))},btn=$('#send'),files=()=>$('#pending').children.length;
const msgs=()=>$('#msgs').textContent,file=n=>new File(['x'],n,{type:'text/plain'});
let release=null;const sent=[],stops=[],of=window.fetch;
window.fetch=(u,o)=>{if(u==='/api/chat')sent.push(JSON.parse(o.body));if(u==='/api/stop')stops.push(JSON.parse(o.body).run_id);
  return u==='/api/upload'&&release===null?new Promise(r=>{release=()=>r(of(u,o))}):of(u,o)};
const pa=go('SLOW A');await W(()=>G.agents.slow==='replying');const A=cur(),runA=curRun();
ok('A 執行中顯示停止',btn.className==='stop');
type('A 的草稿');$('#newChat').click();
ok('切到新對話：可送出、輸入框是空的',btn.className===''&&inp.value===''&&!curRun()&&runs.size===1);
ok('A 的進度不會畫到別的對話',!Object.values(G.agents).includes('replying')&&G.router==='idle',JSON.stringify(G.agents));
type('PAIR B');btn.click();await W(()=>sent.length===2);const B=cur(),runB=curRun();
ok('A 執行中 B 也送得出去',B!==A&&runs.size===2&&sent[1].message==='PAIR B'&&sent[1].run_id!==sent[0].run_id&&inp.value==='');
await W(()=>!runs.has(B.id));await new Promise(r=>setTimeout(r,100));
ok('B 先完成，A 還在跑',runs.get(A.id)===runA&&btn.className===''&&msgs().includes('CLAUDE-REPLY')&&!msgs().includes('SLOW A'));
await openChat(A);ok('切回 A：草稿還在、仍可停止',inp.value==='A 的草稿'&&btn.className==='stop'&&msgs().includes('SLOW A')&&!msgs().includes('PAIR B'));
ok('切回 A：關係圖恢復執行中',G.agents.slow==='thinking'||G.agents.slow==='replying',JSON.stringify(G.agents));
await openChat(B);const pb=go('SLOW B2');await W(()=>G.agents.slow==='replying');const runB2=curRun();
btn.click();await pb;
ok('停止只停目前的對話',stops.join()===runB2.runId&&!runs.has(B.id)&&runs.get(A.id)===runA&&B.messages.at(-1).parts.some(p=>p.text==='⏹ 已停止')&&A.messages.at(-1).live===true);
await openChat(A);await stop();await pa;ok('再停 A',runs.size===0&&stops[1]===runA.runId&&inp.value==='A 的草稿'&&btn.className==='');
const saved=await Promise.all([A,B].map(c=>apiJson('/api/chats/'+c.id)));
ok('兩個對話各自存檔，沒有混在一起',saved[0].messages.length===2&&saved[1].messages.length===4&&!JSON.stringify(saved[0]).includes('PAIR B')&&!JSON.stringify(saved[1]).includes('SLOW A'));
// 附件：上傳途中切換
addFiles([file('a.txt')]);await W(()=>release);ok('上傳中不能送出',files()===1&&btn.disabled);
await openChat(B);ok('附件不會跟到 B',files()===0&&inp.value==='');
addFiles([file('b.txt')]);type('B 的草稿');await W(()=>draftOf(B.id).files[0].file);
release();await W(()=>draftOf(A.id).files[0].file);ok('A 上傳完成不影響 B',files()===1&&$('#pending').textContent.includes('b.txt'));
await openChat(A);ok('A 的附件與草稿都在',files()===1&&$('#pending').textContent.includes('a.txt')&&inp.value==='A 的草稿'&&!btn.disabled);
pickTarget('gem');btn.click();await W(()=>sent.length===4);await W(()=>!runs.size);
ok('只送出 A 的附件',sent[3].message==='A 的草稿'&&sent[3].files.length===1&&sent[3].files[0]===A.messages.at(-2).files[0].url.split('/').pop().split('?')[0],JSON.stringify(sent[3].files)+JSON.stringify(A.messages.at(-2).files));
ok('送出後清空 A',files()===0&&inp.value==='');
await openChat(B);ok('B 的草稿沒有被清掉',files()===1&&inp.value==='B 的草稿');
// 上限
let msg='';window.alert=m=>{msg=m};for(let i=0;i<MAX_RUNS;i++)runs.set('z'+i,{chatId:'z'+i});
const k=sent.length;await send();ok('超過上限會提示，草稿保留',msg.includes('最多同時')&&sent.length===k&&inp.value==='B 的草稿');
msg='';await asRun();ok('超過上限時助理也不會開始',msg.includes('最多同時')&&!asRunning&&sent.length===k);
msg='';runs.delete('z0');asRunning={};await send();ok('助理執行中也算一個',msg.includes('最多同時')&&sent.length===k);asRunning=null;runs.clear();
"""


@unittest.skipUnless(BROWSER, "找不到 Edge / Chrome")
class UiTest(unittest.TestCase):
    def test_revision_and_assistant(self):
        self.check(run_page(r"""
const c={id:'queue', messages:[],title:'old'};
await Promise.all([saveChat(c), mutateChat(c,'POST',{title:'new'}),saveChat(c)]);
const stored=await apiJson('/api/chats/queue');
ok('佇列保留設定',stored.revision===3 && stored.title==='new',JSON.stringify(stored));
await Promise.all([saveChat(c),deleteChat(c)]);
ok('儲存後刪除',!(await apiJson('/api/chats')).chats.some(x=>x.id==='queue'));
AS={last:{at:Date.now(),text:'## 重點\n摘要\n## 天氣\n晴'},approved:['WebSearch'],allowed_tools:[]};
asDenied=['mcp__unknown__write','WebSearch'];asRender();
ok('摘要分類與授權',$('#asTabs').children.length===2 && document.querySelectorAll('.asdeny button').length===1);
{const big={id:'big',title:'t',messages:[{role:'user',text:'x'.repeat(41*1048576)}]};store.chats.push(big);await saveChat(big);
ok('對話太大時說明原因',$('.hint').textContent.startsWith('⚠ 對話太大，無法儲存')&&!$('.hint').textContent.includes('fetch'),$('.hint').textContent);}
{const img={type:'image',url:'/uploads/tool-'+'a'.repeat(64)+'.png'};
ok('工具圖片可顯示',resultImages([img]).includes(withTok(img.url)));
ok('舊圖可顯示',resultImages([{type:'image',source:{type:'base64',media_type:'image/png',data:'QUJD'}}]).includes('data:image/png;base64,QUJD'));
ok('不向外部網址傳送 token',!resultImages([{type:'image',url:'https://example.com/'}]));}
{const mk=mb=>({id:'sz'+mb,title:'t',mode:'graph',messages:[{role:'user',text:'x'.repeat(mb*1048576)}]}),hint=()=>$('.hint').textContent;
ok('沒存到的對話會記住',unsaved.has('big')&&!window.dispatchEvent(new Event('beforeunload',{cancelable:true})));unsaved.clear();
ok('都存好了就不詢問',window.dispatchEvent(new Event('beforeunload',{cancelable:true})));
const a=mk(31);await saveChat(a);ok('快滿時提醒',hint().includes('31 MB')&&!unsaved.size,hint());
await saveChat(mk(1));ok('小的對話不提醒',!hint().includes('⚠'),hint());
let said='',sent=0;const of=window.fetch,oa=window.alert;window.alert=m=>{said=m};window.fetch=(u,o)=>{if(u==='/api/chat')sent++;return of(u,o)};
const f=mk(39);store.chats.push(f);setCurrent(f.id);await go('再做一件事');
ok('滿了就不執行，文字保留',said.includes('快滿了')&&sent===0&&inp.value==='再做一件事'&&f.messages.length===1&&!runs.size,said);
window.alert=oa;window.fetch=of;inp.value='';setCurrent(null);
const st={},am={parts:[]};for(let i=0;i<4;i++)handle({type:'output',text:'y'.repeat(100000)+i},{id:'q'},am,st);
ok('Shell 輸出有上限，保留最後',am.parts[0].text.length<250100&&am.parts[0].text.endsWith('3'),am.parts[0].text.length);}
ok('當天快取',sameDay(AS.last.at, Date.now())&&!sameDay(0, Date.now()));
""", timeout=15))

    def test_parallel_chats(self):
        with open(providers.KEY_FILE, "w") as f:
            f.write(graph.base.GOOD)
        self.check(run_page(PARALLEL))

    def test_graph_page(self):
        with open(providers.KEY_FILE, "w") as f:
            f.write(base.GOOD)
        # 模擬的 agent 都是外部的，補幾個固定的 Claude agent
        with open(server.AGENTS_FILE, encoding="utf-8") as f:
            data = json.load(f)
        data["agents"] += [{"id": "f%d" % i, "name": "F%d" % i} for i in range(1, 5)]
        old, server.AGENTS_FILE = server.AGENTS_FILE, os.path.join(TMP.name, "ui_agents.json")
        try:
            with open(server.AGENTS_FILE, "w", encoding="utf-8") as f:
                json.dump(data, f)
            self.check(run_page(SCRIPT))
        finally:
            server.AGENTS_FILE = old

    def setUp(self):
        openai_codex.set_mode("api")
        openai_codex._models.update(key=None, at=0, data=[])
        with open(openai_codex.KEY_FILE, "w") as f:
            f.write(base.GOOD)

    def test_chatgpt_panel(self):
        os.remove(openai_codex.KEY_FILE)
        self.check(run_page(GPT_PAGE))

    def test_picks_per_chat(self):
        with open(providers.KEY_FILE, "w") as f:
            f.write(base.GOOD)
        self.check(run_page(PICKS))

    def test_usage_follows_ai(self):
        self.check(run_page(USAGE_PAGE))

    def test_topbar_is_one_row(self):
        self.check(run_page(TOPBAR))

    def test_suggest(self):
        with open(providers.KEY_FILE, "w") as f:
            f.write(base.GOOD)
        self.check(run_page(SUGGEST))

    def test_discuss(self):
        with open(providers.KEY_FILE, "w") as f:
            f.write(base.GOOD)
        self.check(run_page(DISCUSS))

    def test_external_agents(self):
        self.external(1300)

    def test_external_agents_narrow(self):   # 固定區會排成兩排
        self.external(900)

    def external(self, width):
        # 內建設定再加上 ChatGPT agent，確認自訂的外部 agent 也能用
        with open(os.path.join(server.BASE, "agents.json"), encoding="utf-8") as f:
            data = json.load(f)
        data["agents"].insert(-1, {"id": "chatgpt", "name": "ChatGPT", "icon": "🤖", "provider": "openai"})
        old, server.AGENTS_FILE = server.AGENTS_FILE, os.path.join(TMP.name, "agents_external.json")
        try:
            with open(server.AGENTS_FILE, "w", encoding="utf-8") as f:
                json.dump(data, f)
            with open(providers.KEY_FILE, "w") as f:
                f.write(base.GOOD)
            self.check(run_page(EXTERNAL, width=width))
            self.check(run_page(REVIEW_LAYOUT, width=width, shot=os.environ.get("UI_SHOT") and "%s_%d.png" % (os.environ["UI_SHOT"], width)))
        finally:
            server.AGENTS_FILE = old

    def test_no_gpt_agent(self):
        old, server.AGENTS_FILE = server.AGENTS_FILE, os.path.join(server.BASE, "agents.json")
        try:
            with open(providers.KEY_FILE, "w") as f:
                f.write(base.GOOD)
            self.check(run_page(NO_GPT))
        finally:
            server.AGENTS_FILE = old

    def test_long_paths_do_not_move_agents(self):
        agents, server.AGENTS_FILE = server.AGENTS_FILE, os.path.join(server.BASE, "agents.json")
        try:
            for height in (1000, 750):
                self.check(run_page(TALL, height=height))
        finally:
            server.AGENTS_FILE = agents

    def check(self, results):
        if hasattr(sys.stdout, "reconfigure"):   # Windows 終端機印不出 ⚠ 之類的字元
            sys.stdout.reconfigure(errors="replace")
        for name, passed, extra in results:
            with self.subTest(name):
                self.assertTrue(passed, extra)
            print("PASS" if passed else "FAIL", name, extra)


if __name__ == "__main__":
    unittest.main()
