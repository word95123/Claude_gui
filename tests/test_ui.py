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
const pill=()=>document.querySelector('.gext'),menu=()=>[...document.querySelectorAll('#extMenu button')];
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
await p;
ok('回覆分開顯示',document.querySelectorAll('.agsec').length===2);
ok('預設顯示第一個分頁',active()==='Claude'&&lanes().length===1&&lanes()[0].textContent.includes('沒有使用工具'));
tab('Gemini');ok('Gemini agent 的底層是 Gemini API',active()==='Gemini'&&lanes().length===1&&lanes()[0].textContent.includes('Gemini API'));

// 重播 Claude 開 subagent 的事件
const c=cur(),am={role:'assistant',parts:[],live:true},st={deltaMsgs:new Set(),tools:{}};
c.messages.push({role:'user',text:'sub'},am);running={runId:'x',ctrl:new AbortController(),chatId:c.id};renderChat();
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
handle({type:'agent_exit',agent:'cl',code:0},c,am,st);am.live=false;running=null;await saveChat(c);renderChat();
const last=document.querySelector('#msgs > :last-child .as');
ok('subagent 內容收在它的工具裡',last.querySelector('.sublog').textContent.includes('SUBTEXT')&&[...last.children].filter(x=>x.tagName==='P').map(x=>x.textContent).join()==='MAINTEXT');
ok('上半部完全沒有移動',top_()===before);
ok('高度有上限，沒有撐出網頁捲軸',$('#graphView').offsetHeight>h0&&$('#graphView').offsetHeight<=h0+190+32+46&&document.documentElement.scrollHeight<=innerHeight,h0+'→'+$('#graphView').offsetHeight);
ok('路徑連到 agent',document.querySelectorAll('.pedge.done').length===1);
const key=$('#gPaths').textContent;store.chats=[];await refreshList();await openChat(store.chats.find(x=>x.id===c.id));
ok('重新載入後可重畫',$('#gPaths').textContent===key&&key.includes('Nested'));
$('#newChat').click();ok('新對話會清空',lanes().length===0&&$('#graphView').offsetHeight===h0);
p=go('SLOW');await W(()=>G.agents.slow==='replying');await stop();await p;
ok('停止',document.querySelectorAll('.agsec.stopped').length===2&&!running);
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
    pre = ('<script>localStorage.setItem("cg_settings",\'{"mode":"graph"}\');'
           'if(location.hash)localStorage.setItem("cg_current",location.hash.slice(1))</script>')
    post = ("<script>if(!location.hash)(async()=>{" + HELPERS + "try{" + script +
            "}catch(e){ok('例外',false,e.stack)}"
            "await apiJson('/api/chats/RESULT',{method:'PUT',body:JSON.stringify({messages:R,cur:store.current})})})()</script>")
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
    return data["messages"]


# 真實的 agent 數量 (兩排) 加上很長的路徑：上半部不能位移，輸入框要看得到
EXTERNAL = r"""
await W(()=>GEM.configured&&node('coder')&&document.activeElement===inp);
const ids=()=>[...document.querySelectorAll('.gnode')].map(n=>n.dataset.id).join(),FIX='router,coder,writer,analyst,image,general';
const before=top_(),h0=$('#graphView').offsetHeight,edgeOn=id=>document.querySelector(`.gedge[data-id="${id}"]`).classList.contains('done');
ok('固定區只有五個 agent',ids()===FIX,ids());
ok('平常收成＋外部',pill()?.textContent==='＋外部'&&$('#extMenu').hidden);
pill().click();ok('點開可選 Gemini 與 ChatGPT',!$('#extMenu').hidden&&menu().map(b=>b.dataset.id).join()==='chatgpt,gemini');
const r=$('#extMenu').getBoundingClientRect();ok('選單在畫面內',r.top>=0&&r.bottom<=innerHeight&&r.right<=innerWidth);
document.dispatchEvent(new KeyboardEvent('keydown',{key:'Escape'}));ok('Esc 關閉選單',$('#extMenu').hidden);
pill().click();menu().find(b=>b.dataset.id==='gemini').click();
ok('選了就成為對話對象',settings.graphTarget==='gemini'&&node('gemini').classList.contains('sel')&&!node('chatgpt')&&inp.placeholder.includes('Gemini'));
pickTarget('router');ok('沒送出就改回自動分派會收回',ids()===FIX);
pill().click();menu().find(b=>b.dataset.id==='gemini').click();
await go('hi');const c=cur();
ok('直接對話由 Gemini 回覆',$('#msgs').textContent.includes('你好世界')&&node('gemini').classList.contains('done')&&active()==='Gemini');
pickTarget('router');ok('用過就保留',!!node('gemini')&&node('gemini').classList.contains('done'));
const add=(id,parts=[])=>{c.messages.push({role:'user',text:'q'},{role:'assistant',parts:[{kind:'route',agent:id,agents:[{id,name:id,state:'done'}]},...parts]});renderChat()};
add('image',[{kind:'tool',id:'g1',ag:'image',name:'Bash',input:{command:'python C:/p/tools/gemini.py image x'},result:'r'}]);
ok('這一輪沒參與就不亮',node('gemini').classList.contains('idle')&&!edgeOn('gemini')&&node('image').classList.contains('done')&&edgeOn('image'));
ok('圖片處理呼叫 Gemini 算在 Claude 分頁',tabs().map(b=>b.dataset.tab).join()==='Claude'&&lanes()[0].textContent.includes('Gemini API'));
add('chatgpt',[{kind:'tool',id:'o1',ag:'chatgpt',name:'Bash',input:{command:'python C:/p/tools/openai_chat.py ask x'},result:'r'}]);
ok('ChatGPT 分支與分頁',node('chatgpt').classList.contains('done')&&edgeOn('chatgpt')&&!!node('gemini')&&!pill()&&tabs().map(b=>b.dataset.tab).join()==='ChatGPT'&&lanes()[0].textContent.includes('OpenAI API'));
ok('展開外部分支時固定區不動',top_()===before);
const nd=[...document.querySelectorAll('.gnode')].map(n=>n.getBoundingClientRect());
ok('節點沒有重疊',nd.every((a,i)=>nd.every((b,j)=>i===j||a.right<=b.left||b.right<=a.left||a.bottom<=b.top||b.bottom<=a.top)));
await saveChat(c);$('#newChat').click();
ok('開新對話時收回',ids()===FIX&&!!pill()&&tabs().length===0&&$('#graphView').offsetHeight===h0&&top_()===before);
await openChat(c);ok('切回原對話會再出現',!!node('gemini')&&!!node('chatgpt'));
c.messages=[{role:'user',text:'q'},{role:'assistant',parts:[{kind:'route',agent:'image',agents:[{id:'image',name:'i',state:'done'}]},{kind:'tool',id:'g1',ag:'image',name:'Bash',input:{command:'python C:/p/tools/gemini.py image x'},result:'r'}]}];renderChat();
ok('只有圖片處理用 Gemini 時不顯示分支',ids()===FIX);
$('#newChat').click();pill().click();menu().find(b=>b.dataset.id==='chatgpt').click();$('#newChat').click();
ok('選了沒用，開新對話也收回',settings.graphTarget===''&&ids()===FIX);
AGENTS.agents.find(a=>a.id==='gemini').unavailable='尚未設定 key';pill().click();menu().find(b=>b.dataset.id==='gemini').click();
ok('Gemini 沒有 key 時帶去設定',settings.mcpOpen&&!settings.toolsOpen&&settings.graphTarget===''&&document.activeElement===$('#gemKey'));
openPanel('');
"""

# ChatGPT：設定面板的兩種授權方式、模型選單、對話
GPT_PAGE = r"""
await W(()=>GPT.mode&&document.activeElement===inp);
settings.mode='claude';const shown=()=>['#tools','#mcp'].filter(s=>$(s).offsetWidth).join();
openPanel('');ok('面板預設可全部關閉',shown()==='');
$('#toggleTools').click();ok('工具面板沒有 ChatGPT、Gemini',shown()==='#tools'&&!$('#tools #gptCard')&&!$('#tools #gemCard')&&!!$('#tools #pluginCard'),shown());
$('#toggleMcp').click();ok('MCP 面板有 ChatGPT、Gemini，並取代工具面板',shown()==='#mcp'&&$('#mcp #gptCard').offsetHeight>0&&$('#mcp #gemCard').offsetHeight>0,shown());
$('#closeMcp').click();ok('可關閉 MCP 面板',shown()==='');openPanel('tools');
const opts=()=>[...$('#gptModels').children].map(o=>o.value).join();
ok('沒有 key 時選單帶去設定',opts()==='setup-gpt'&&$('#gptStatus').textContent==='還沒有設定 API key',opts());
$('#model').value='setup-gpt';$('#model').onchange();ok('設定授權會打開 MCP 面板',shown()==='#mcp');ok('游標移到 key 欄位',document.activeElement===$('#gptKey')&&settings.model!=='setup-gpt');
$('#gptKey').value='bad-key-1234567890';$('#gptSave').click();await W(()=>$('#gptStatus').textContent.startsWith('⚠'));
ok('錯誤的 key 會提示',$('#gptStatus').textContent.includes('無效')&&!$('#gptKey').disabled);
$('#gptKey').value='good-key-1234567890';$('#gptSave').click();await W(()=>!GPT.problem);
ok('設定 key 後可選模型',opts()==='gpt:,gpt:gpt-6.1,gpt:gpt-5-codex'&&$('#gptKey').value===''&&!$('#gptRemove').hidden,opts());
$('#model').value='gpt:gpt-6.1';$('#model').onchange();
ok('選了 GPT 仍可調整權限',$('#pmField').style.display===''&&$('#modeChip').textContent.includes('ChatGPT'));
await go('hi');const c=cur();
ok('回覆與工具顯示',$('#msgs').textContent.includes('GPT-REPLY')&&document.querySelectorAll('#msgs .tool').length===2&&!$('#msgs').textContent.includes('NOISE')&&!document.querySelector('#msgs .err'));
ok('記住 Codex 的 session',c.sessionId.startsWith('codex:')&&c.gpt==='gpt:gpt-6.1');
await go('again');ok('同一對話續聊',cur()===c&&c.messages.length===4);
await go('LIMIT');ok('錯誤不會顯示 Claude 登入提示',document.querySelector('#msgs .err')&&!$('#msgs').textContent.includes('claude auth login'));
settings.model='';applySettings();ok('切回 Claude 會提示開新對話',inp.placeholder.includes('Claude 看不到'));
await openChat(c);ok('切回對話時模型跟著切',settings.model==='gpt:gpt-6.1');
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


@unittest.skipUnless(BROWSER, "找不到 Edge / Chrome")
class UiTest(unittest.TestCase):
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

    def test_external_agents(self):
        old, server.AGENTS_FILE = server.AGENTS_FILE, os.path.join(server.BASE, "agents.json")
        try:
            with open(providers.KEY_FILE, "w") as f:
                f.write(base.GOOD)
            for width in (1300, 900):   # 900：固定區會排成兩排
                self.check(run_page(EXTERNAL, width=width))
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
