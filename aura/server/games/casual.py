"""AURA Game Studio — casual templates: flap, memory, minesweeper,
tic-tac-toe (vs a minimax bot)."""

from . import themes


# ── flap ──────────────────────────────────────────────────────────────
FLAP_BODY = """<div class="hud">Score <b id="score">0</b> &middot; Best <b id="best">0</b></div>
<canvas id="g" width="400" height="560"></canvas>
<div class="controls"><button id="restart">Restart</button></div>
<div class="msg" id="msg"></div>
<div class="hint">Click / Space / tap to flap</div>"""

FLAP_SCRIPT = """var cv=document.getElementById('g'),ctx=cv.getContext('2d');
var W=cv.width,H=cv.height,GAP={{GAP}},PW=64,SPACING=210,SPEED=2.2;
var BG='{{BG}}',FG='{{FG}}',ACC='{{ACC}}',ACC2='{{ACC2}}';
var BX=110,bird,pipes,score,best,state,t;
best=0;
try{best=parseInt(localStorage.getItem('aura_flap_best')||'0',10)||0;}catch(e){best=0;}
function $(id){return document.getElementById(id);}
function hud(){$('score').textContent=score;$('best').textContent=best;}
function msg(x){$('msg').textContent=x;}
function reset(){
  bird={y:H/2,v:0};pipes=[];score=0;state='ready';hud();
  msg('Click, Space, or tap to start');
  spawn(W+40);draw();
}
function spawn(x){
  var margin=90;
  var gy=margin+Math.random()*(H-2*margin-GAP);
  pipes.push({x:x,gapY:gy,passed:false});
}
function flap(){
  if(state==='over')return;
  if(state==='ready'){state='play';msg('');}
  bird.v=-7.5;
}
function step(){
  if(state==='play'){
    var i,p;
    bird.v+=0.45;bird.y+=bird.v;
    for(i=0;i<pipes.length;i++){
      p=pipes[i];p.x-=SPEED;
      if(!p.passed&&p.x+PW<BX-12){p.passed=true;score++;hud();}
    }
    if(pipes.length&&pipes[0].x<-PW-10)pipes.shift();
    var last=pipes[pipes.length-1];
    if(!last||last.x<W-SPACING+SPEED)spawn(last?last.x+SPACING:W+10);
    if(score>best){best=score;
      try{localStorage.setItem('aura_flap_best',String(best));}catch(e){}hud();}
    if(bird.y<-14||bird.y>H-14){die();return;}
    for(i=0;i<pipes.length;i++){
      p=pipes[i];
      if(BX+12>p.x&&BX-12<p.x+PW){
        if(bird.y-12<p.gapY||bird.y+12>p.gapY+GAP){die();return;}
      }
    }
  }
  draw();
  requestAnimationFrame(step);
}
function die(){state='over';
  msg('Game over — score '+score+'. Press Enter or Restart.');}
function draw(){
  var i,p;
  ctx.fillStyle=BG;ctx.fillRect(0,0,W,H);
  ctx.fillStyle=ACC2;
  for(i=0;i<pipes.length;i++){
    p=pipes[i];
    ctx.fillRect(p.x,0,PW,p.gapY);
    ctx.fillRect(p.x,p.gapY+GAP,PW,H-p.gapY-GAP);
  }
  ctx.fillStyle=ACC;ctx.beginPath();ctx.arc(BX,bird.y,13,0,7);ctx.fill();
  ctx.fillStyle='#fff';ctx.beginPath();ctx.arc(BX+4,bird.y-3,4,0,7);ctx.fill();
  ctx.fillStyle='#000';ctx.beginPath();ctx.arc(BX+5,bird.y-3,2,0,7);ctx.fill();
  ctx.fillStyle=FG;ctx.font='bold 34px system-ui,sans-serif';
  ctx.textAlign='center';
  ctx.fillText(String(score),W/2,52);
}
document.addEventListener('keydown',function(e){
  if(e.key===' '){flap();e.preventDefault();}
  else if(e.key==='Enter'&&state==='over'){reset();e.preventDefault();}
});
cv.addEventListener('mousedown',flap);
cv.addEventListener('touchstart',function(e){flap();e.preventDefault();},
  {passive:false});
$('restart').addEventListener('click',reset);
reset();
requestAnimationFrame(step);"""


def render_flap(c):
    gap = (120, 150, 180)[max(0, min(2, int(c["gap"]) - 1))]
    script = FLAP_SCRIPT.replace("{{GAP}}", str(gap))
    pal = themes.palette(c["theme"])
    for key in ("BG", "FG", "ACC", "ACC2"):
        script = script.replace("{{" + key + "}}", pal[key.lower()])
    return themes.shell(c["title"], c["theme"], FLAP_BODY, script)


# ── memory ────────────────────────────────────────────────────────────
MEMORY_BODY = """<div class="hud">Moves <b id="moves">0</b> &middot; Pairs <b id="pairs">0/{{PAIRS}}</b> &middot; Time <b id="time">0s</b></div>
<div class="board" id="board"></div>
<div class="controls"><button id="restart">Restart</button></div>
<div class="msg" id="msg"></div>
<div class="hint">Tap two cards to match the pair</div>"""

MEMORY_CSS = """.board{display:grid;gap:8px;justify-content:center;}
.card{width:64px;height:64px;perspective:300px;background:none;padding:0;}
.card .in{position:relative;width:100%;height:100%;
  transition:transform 0.35s;transform-style:preserve-3d;}
.card.open .in{transform:rotateY(180deg);}
.face{position:absolute;inset:0;display:flex;align-items:center;
  justify-content:center;font-size:30px;border-radius:10px;
  border:2px solid var(--acc);backface-visibility:hidden;
  -webkit-backface-visibility:hidden;}
.front{background:var(--acc);color:var(--bg);}
.back{background:#000;color:var(--fg);transform:rotateY(180deg);}
.card.done .back{border-color:var(--acc2);}
@media (max-width:480px){.card{width:52px;height:52px;}.face{font-size:24px;}}"""

MEMORY_SCRIPT = """var EMOJI=['\\u{1F436}','\\u{1F431}','\\u{1F42D}','\\u{1F439}','\\u{1F430}','\\u{1F98A}','\\u{1F43B}','\\u{1F43C}','\\u{1F428}','\\u{1F42F}','\\u{1F981}','\\u{1F42E}'];
var PAIRS={{PAIRS}},COLS={{COLS}};
var deck,first,lock,moves,matched,secs,timer,started;
function $(id){return document.getElementById(id);}
function hud(){$('moves').textContent=moves;
  $('pairs').textContent=matched+'/'+PAIRS;$('time').textContent=secs+'s';}
function msg(t){$('msg').textContent=t;}
function shuffle(a){
  var i,j,tmp;
  for(i=a.length-1;i>0;i--){j=(Math.random()*(i+1))|0;
    tmp=a[i];a[i]=a[j];a[j]=tmp;}
  return a;
}
function reset(){
  var i;
  deck=shuffle(EMOJI.slice(0,PAIRS).concat(EMOJI.slice(0,PAIRS)));
  first=null;lock=false;moves=0;matched=0;secs=0;started=false;
  if(timer)clearInterval(timer);
  var bd=$('board');bd.innerHTML='';
  bd.style.gridTemplateColumns='repeat('+COLS+',auto)';
  for(i=0;i<deck.length;i++){
    var b=document.createElement('button');
    b.className='card';b.dataset.i=i;
    b.innerHTML='<span class="in"><span class="face front">?</span>'+
      '<span class="face back">'+deck[i]+'</span></span>';
    b.addEventListener('click',flip);
    bd.appendChild(b);
  }
  msg('');hud();
}
function tick(){secs++;$('time').textContent=secs+'s';}
function flip(){
  if(lock||this.classList.contains('open'))return;
  if(!started){started=true;timer=setInterval(tick,1000);}
  this.classList.add('open');
  if(!first){first=this;return;}
  moves++;hud();
  var a=first,b=this;first=null;
  if(deck[a.dataset.i]===deck[b.dataset.i]){
    a.classList.add('done');b.classList.add('done');
    matched++;hud();
    if(matched===PAIRS){
      clearInterval(timer);
      msg('Solved in '+moves+' moves and '+secs+'s!');
    }
  }else{
    lock=true;
    setTimeout(function(){a.classList.remove('open');
      b.classList.remove('open');lock=false;},650);
  }
}
$('restart').addEventListener('click',reset);
reset();"""


def render_memory(c):
    pairs = int(c["pairs"])
    cols = 3 if pairs <= 6 else (4 if pairs <= 10 else 6)
    body = MEMORY_BODY.replace("{{PAIRS}}", str(pairs))
    script = MEMORY_SCRIPT.replace("{{PAIRS}}", str(pairs))
    script = script.replace("{{COLS}}", str(cols))
    return themes.shell(c["title"], c["theme"], body, script, MEMORY_CSS)


# ── minesweeper ───────────────────────────────────────────────────────
MINES_BODY = """<div class="hud">Mines <b id="left">0</b> &middot; Revealed <b id="rev">0</b></div>
<div class="board" id="board"></div>
<div class="controls"><button id="restart">Restart</button>
<button class="ghost" id="flagmode">Flag: off</button></div>
<div class="msg" id="msg"></div>
<div class="hint">Click to reveal &middot; right-click (or Flag mode) to flag &middot; first click is always safe</div>"""

MINES_CSS = """.board{display:grid;gap:3px;justify-content:center;}
.cell{width:34px;height:34px;font-size:17px;font-weight:700;
  border-radius:6px;padding:0;background:var(--acc);color:var(--bg);
  border:none;}
.cell.open{background:#000;color:var(--fg);border:1px solid var(--acc);}
.cell.boom{background:#a31212;color:#fff;}
.cell.flagged{color:var(--bg);}
@media (max-width:480px){.cell{width:29px;height:29px;font-size:15px;}}"""

MINES_SCRIPT = """var S={{SIZE}},M={{MINES}};
var NCOL=['','','#4da3ff','#7dffb2','#ffb52e','#ff5d5d','#c792ea','#00f0ff','#ff2fb3','#ffffff'];
var grid,over,won,flagMode,firstMove,revealed,flags;
function $(id){return document.getElementById(id);}
function hud(){$('left').textContent=(M-flags);
  $('rev').textContent=(revealed+'/'+(S*S-M));}
function msg(t){$('msg').textContent=t;}
function neighbors(r,c){
  var out,dr,dc,nr,nc;
  out=[];
  for(dr=-1;dr<=1;dr++)for(dc=-1;dc<=1;dc++){
    if(!dr&&!dc)continue;
    nr=r+dr;nc=c+dc;
    if(nr>=0&&nc>=0&&nr<S&&nc<S)out.push([nr,nc]);
  }
  return out;
}
function reset(){
  var r,c,i,n,cell,nb,k;
  grid=[];over=false;won=false;firstMove=true;revealed=0;flags=0;
  for(r=0;r<S;r++){grid.push([]);
    for(c=0;c<S;c++)grid[r].push({mine:false,open:false,flag:false,n:0});}
  var placed=0,guard=0;
  while(placed<M&&guard<M*50){
    guard++;
    r=(Math.random()*S)|0;c=(Math.random()*S)|0;
    if(grid[r][c].mine)continue;
    grid[r][c].mine=true;placed++;
  }
  for(r=0;r<S;r++)for(c=0;c<S;c++){
    nb=neighbors(r,c);n=0;
    for(k=0;k<nb.length;k++)if(grid[nb[k][0]][nb[k][1]].mine)n++;
    grid[r][c].n=n;
  }
  var bd=$('board');bd.innerHTML='';
  bd.style.gridTemplateColumns='repeat('+S+',auto)';
  for(r=0;r<S;r++)for(c=0;c<S;c++){
    cell=document.createElement('button');
    cell.className='cell';cell.dataset.r=r;cell.dataset.c=c;
    cell.textContent='';
    (function(el){
      el.addEventListener('click',function(){act(el,false);});
      el.addEventListener('contextmenu',function(e){
        e.preventDefault();act(el,true);});
    })(cell);
    bd.appendChild(cell);
  }
  $('flagmode').textContent='Flag: off';flagMode=false;
  msg('');hud();
}
function act(el,alt){
  var r=+el.dataset.r,c=+el.dataset.c,cell;
  if(over||won)return;
  cell=grid[r][c];
  if(alt||flagMode){
    if(cell.open)return;
    cell.flag=!cell.flag;flags+=cell.flag?1:-1;
    el.textContent=cell.flag?'\\u2691':''; 
    el.classList.toggle('flagged',cell.flag);hud();return;
  }
  if(cell.flag||cell.open)return;
  if(firstMove){
    firstMove=false;
    if(cell.mine){
      var r2,c2,done=false;
      cell.mine=false;
      for(r2=0;r2<S&&!done;r2++)for(c2=0;c2<S&&!done;c2++){
        if(!grid[r2][c2].mine&&(r2!==r||c2!==c)){
          grid[r2][c2].mine=true;done=true;}
      }
      recount();
    }
  }
  if(cell.mine){boom(el);return;}
  flood(r,c);
  if(revealed===S*S-M){won=true;showAll(false);
    msg('Cleared! Toggle Restart to play again.');}
  hud();
}
function recount(){
  var r,c,nb,k,n;
  for(r=0;r<S;r++)for(c=0;c<S;c++){
    nb=neighbors(r,c);n=0;
    for(k=0;k<nb.length;k++)if(grid[nb[k][0]][nb[k][1]].mine)n++;
    grid[r][c].n=n;
  }
}
function paint(r,c){
  var bd=$('board'),el=bd.children[r*S+c],cell=grid[r][c];
  el.classList.add('open');
  if(cell.n>0){el.textContent=cell.n;
    el.style.color=NCOL[cell.n]||'#fff';}
  else el.textContent='';
}
function flood(r,c){
  var stack=[[r,c]],cur,cell,nb,k;
  while(stack.length){
    cur=stack.pop();cell=grid[cur[0]][cur[1]];
    if(cell.open||cell.flag||cell.mine)continue;
    cell.open=true;revealed++;paint(cur[0],cur[1]);
    if(cell.n===0){
      nb=neighbors(cur[0],cur[1]);
      for(k=0;k<nb.length;k++)stack.push(nb[k]);
    }
  }
}
function showAll(lost){
  var r,c,cell,el,bd=$('board');
  for(r=0;r<S;r++)for(c=0;c<S;c++){
    cell=grid[r][c];el=bd.children[r*S+c];
    if(cell.mine){el.textContent='\\u{1F4A3}';
      if(lost)el.classList.add('open');}
  }
}
function boom(el){
  over=true;showAll(true);el.classList.add('boom');
  msg('Boom! Press Restart to try again.');hud();
}
$('restart').addEventListener('click',reset);
$('flagmode').addEventListener('click',function(){
  flagMode=!flagMode;
  this.textContent='Flag: '+(flagMode?'on':'off');
});
reset();"""


def render_mines(c):
    size = int(c["size"])
    mines = min(int(c["mines"]), size * size - 8)
    script = MINES_SCRIPT.replace("{{SIZE}}", str(size))
    script = script.replace("{{MINES}}", str(mines))
    return themes.shell(c["title"], c["theme"], MINES_BODY, script, MINES_CSS)


# ── tictactoe ─────────────────────────────────────────────────────────
TTT_BODY = """<div class="hud">You (X) <b id="w">0</b> &middot; Bot (O) <b id="l">0</b> &middot; Draws <b id="d">0</b></div>
<div id="board"></div>
<div class="controls"><button id="restart">Restart</button></div>
<div class="msg" id="msg"></div>
<div class="hint">You are X — click a square. Hard mode never loses.</div>"""

TTT_SCRIPT = """var DIFF='{{DIFF}}';
var COLX='{{ACC}}',COLO='{{ACC2}}',FG='{{FG}}';
var WINS=[[0,1,2],[3,4,5],[6,7,8],[0,3,6],[1,4,7],[2,5,8],[0,4,8],[2,4,6]];
var board,over,tally;
function $(id){return document.getElementById(id);}
function loadTally(){
  tally={w:0,l:0,d:0};
  try{
    var raw=localStorage.getItem('aura_ttt');
    if(raw){var p=JSON.parse(raw);tally.w=p.w|0;tally.l=p.l|0;tally.d=p.d|0;}
  }catch(e){}
}
function saveTally(){
  try{localStorage.setItem('aura_ttt',JSON.stringify(tally));}catch(e){}
}
function hud(){$('w').textContent=tally.w;$('l').textContent=tally.l;$('d').textContent=tally.d;}
function msg(x){$('msg').textContent=x;}
function winner(b){
  for(var i=0;i<WINS.length;i++){
    var a=WINS[i];
    if(b[a[0]]&&b[a[0]]===b[a[1]]&&b[a[1]]===b[a[2]])return b[a[0]];
  }
  return b.indexOf('')<0?'D':null;
}
function minimax(b,turn,depth){
  var w=winner(b);
  if(w==='O')return 10-depth;
  if(w==='X')return depth-10;
  if(w==='D')return 0;
  var best=turn==='O'?-99:99,i,s;
  for(i=0;i<9;i++){
    if(b[i])continue;
    b[i]=turn;
    s=minimax(b,turn==='O'?'X':'O',depth+1);
    b[i]='';
    if(turn==='O'){if(s>best)best=s;}else{if(s<best)best=s;}
  }
  return best;
}
function botMove(){
  var empty=[],i;
  for(i=0;i<9;i++)if(!board[i])empty.push(i);
  if(!empty.length)return;
  var pick;
  if(DIFF==='easy'){
    pick=empty[Math.floor(Math.random()*empty.length)];
  }else{
    var best=-99;
    pick=empty[0];
    for(i=0;i<empty.length;i++){
      board[empty[i]]='O';
      var s=minimax(board,'X',0);
      board[empty[i]]='';
      if(s>best){best=s;pick=empty[i];}
    }
  }
  board[pick]='O';
}
function draw(){
  var bd=$('board');
  bd.innerHTML='';
  for(var i=0;i<9;i++){
    (function(i){
      var c=document.createElement('button');
      c.className='cell';
      c.textContent=board[i];
      c.style.color=board[i]==='X'?COLX:COLO;
      c.addEventListener('click',function(){play(i);});
      bd.appendChild(c);
    })(i);
  }
}
function finish(w){
  over=true;
  if(w==='X'){tally.w++;msg('You win! 🎉');}
  else if(w==='O'){tally.l++;msg('Bot wins! 🤖');}
  else{tally.d++;msg("Draw! Nobody blinks.");}
  saveTally();hud();
}
function play(i){
  if(over||board[i])return;
  board[i]='X';
  var w=winner(board);
  if(w){draw();finish(w);return;}
  botMove();
  w=winner(board);
  draw();
  if(w)finish(w);
  else msg('Your move (X)');
}
function reset(){
  board=['','','','','','','','',''];
  over=false;draw();msg('Your move (X)');
}
function boot(){
  loadTally();hud();reset();
  $('restart').addEventListener('click',reset);
}
boot();"""


TTT_CSS = """#board{display:grid;grid-template-columns:repeat(3,96px);gap:8px;justify-content:center;margin:14px 0;}
.cell{width:96px;height:96px;font-size:44px;font-weight:800;cursor:pointer;border-radius:12px;
border:1px solid rgba(255,255,255,.18);background:rgba(255,255,255,.06);color:#fff;}
.cell:hover{background:rgba(255,255,255,.12);}"""


def render_tictactoe(c):
    script = TTT_SCRIPT.replace("{{DIFF}}",
                                "easy" if c.get("difficulty") == "easy" else "hard")
    pal = themes.palette(c["theme"])
    for key in ("BG", "FG", "ACC", "ACC2"):
        script = script.replace("{{" + key + "}}", pal[key.lower()])
    return themes.shell(c["title"], c["theme"], TTT_BODY, script,
                        extra_css=TTT_CSS)


GAMES = (
    {"id": "flap", "name": "Flappy Clone",
     "desc": "Flap through the pipes. One button, zero mercy.",
     "params": ({"name": "gap", "label": "Pipe gap", "type": "int",
                 "default": 2, "min": 1, "max": 3},),
     "render": render_flap},
    {"id": "memory", "name": "Memory Match",
     "desc": "Flip the cards and match every pair.",
     "params": ({"name": "pairs", "label": "Pairs", "type": "int",
                 "default": 8, "min": 6, "max": 12},),
     "render": render_memory},
    {"id": "tictactoe", "name": "Tic-Tac-Toe",
     "desc": "Noughts and crosses vs the bot. Hard mode never loses.",
     "params": ({"name": "difficulty", "label": "Bot skill",
                 "type": "enum", "default": "hard",
                 "options": ["easy", "hard"]},),
     "render": render_tictactoe},
    {"id": "mines", "name": "Minesweeper",
     "desc": "Clear the field. First click is always safe.",
     "params": ({"name": "size", "label": "Board size", "type": "int",
                 "default": 9, "min": 8, "max": 12},
                {"name": "mines", "label": "Mines", "type": "int",
                 "default": 12, "min": 8, "max": 40},),
     "render": render_mines},
)
