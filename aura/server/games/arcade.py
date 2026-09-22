"""AURA Game Studio — arcade templates: snake, pong, breakout.

Each render(clean) -> full single-file HTML. clean holds validated values
only (numbers clamped, theme allowlisted, title escaped at shell time).
"""

from . import themes


# ── snake ─────────────────────────────────────────────────────────────
SNAKE_BODY = """<div class="hud">Score <b id="score">0</b> &middot; Best <b id="best">0</b></div>
<canvas id="g" width="420" height="420"></canvas>
<div class="controls"><button id="restart">Restart</button></div>
<div class="msg" id="msg"></div>
<div class="hint">Arrows / WASD to steer &middot; swipe on touch &middot; Enter to restart</div>"""

SNAKE_SCRIPT = """var cv=document.getElementById('g'),ctx=cv.getContext('2d');
var N=20,C=21,MS={{SPEED_MS}};
var BG='{{BG}}',ACC='{{ACC}}',ACC2='{{ACC2}}';
var snake,dir,pending,food,score,best,alive,timer;
best=0;
try{best=parseInt(localStorage.getItem('aura_snake_best')||'0',10)||0;}catch(e){best=0;}
function $(id){return document.getElementById(id);}
function hud(){$('score').textContent=score;$('best').textContent=best;}
function msg(t){$('msg').textContent=t;}
function reset(){
  snake=[{x:9,y:10},{x:8,y:10},{x:7,y:10}];dir={x:1,y:0};pending=[];
  score=0;alive=true;placeFood();hud();msg('');
  if(timer)clearInterval(timer);
  timer=setInterval(step,MS);
}
function placeFood(){
  while(true){
    var f={x:(Math.random()*N)|0,y:(Math.random()*N)|0},ok=true;
    for(var i=0;i<snake.length;i++){
      if(snake[i].x===f.x&&snake[i].y===f.y){ok=false;break;}
    }
    if(ok){food=f;return;}
  }
}
function step(){
  if(!alive)return;
  if(pending.length){
    var d=pending.shift();
    if(d.x!==-dir.x||d.y!==-dir.y)dir=d;
  }
  var h={x:snake[0].x+dir.x,y:snake[0].y+dir.y};
  var i;
  if(h.x<0||h.y<0||h.x>=N||h.y>=N){die();return;}
  for(i=0;i<snake.length;i++){
    if(snake[i].x===h.x&&snake[i].y===h.y){die();return;}
  }
  snake.unshift(h);
  if(h.x===food.x&&h.y===food.y){
    score++;
    if(score>best){best=score;
      try{localStorage.setItem('aura_snake_best',String(best));}catch(e){}}
    placeFood();hud();
  }else{snake.pop();}
  draw();
}
function die(){alive=false;clearInterval(timer);
  msg('Game over — score '+score+'. Press Enter or Restart.');}
function draw(){
  var i,s;
  ctx.fillStyle=BG;ctx.fillRect(0,0,cv.width,cv.height);
  ctx.fillStyle=ACC2;
  for(i=0;i<snake.length;i++){s=snake[i];
    ctx.fillRect(s.x*C+1,s.y*C+1,C-2,C-2);}
  ctx.fillStyle=ACC;ctx.beginPath();
  ctx.arc(food.x*C+C/2,food.y*C+C/2,C/2-2,0,7);ctx.fill();
}
function steer(x,y){
  if(pending.length<3)pending.push({x:x,y:y});
}
document.addEventListener('keydown',function(e){
  var k=e.key;
  if(k==='ArrowUp'||k==='w'||k==='W')steer(0,-1);
  else if(k==='ArrowDown'||k==='s'||k==='S')steer(0,1);
  else if(k==='ArrowLeft'||k==='a'||k==='A')steer(-1,0);
  else if(k==='ArrowRight'||k==='d'||k==='D')steer(1,0);
  else if(k==='Enter'&&!alive)reset();
  else return;
  e.preventDefault();
});
var tx=0,ty=0;
cv.addEventListener('touchstart',function(e){
  var t=e.changedTouches[0];tx=t.clientX;ty=t.clientY;e.preventDefault();
},{passive:false});
cv.addEventListener('touchend',function(e){
  var t=e.changedTouches[0],dx=t.clientX-tx,dy=t.clientY-ty;
  if(Math.abs(dx)<12&&Math.abs(dy)<12)return;
  if(Math.abs(dx)>Math.abs(dy))steer(dx>0?1:-1,0);else steer(0,dy>0?1:-1);
  e.preventDefault();
},{passive:false});
$('restart').addEventListener('click',reset);
reset();draw();"""


def render_snake(c):
    ms = 270 - int(c["speed"]) * 42
    script = SNAKE_SCRIPT.replace("{{SPEED_MS}}", str(ms))
    pal = themes.palette(c["theme"])
    for key in ("BG", "ACC", "ACC2"):
        script = script.replace("{{" + key + "}}", pal[key.lower()])
    return themes.shell(c["title"], c["theme"], SNAKE_BODY, script)


# ── pong ──────────────────────────────────────────────────────────────
PONG_BODY = """<div class="hud">You <b id="ps">0</b> &middot; CPU <b id="cs">0</b> &middot; First to <b id="win">5</b></div>
<canvas id="g" width="600" height="400"></canvas>
<div class="controls"><button id="restart">Restart</button></div>
<div class="msg" id="msg"></div>
<div class="hint">Mouse / touch-drag / W-S to move &middot; click or Enter to serve</div>"""

PONG_SCRIPT = """var cv=document.getElementById('g'),ctx=cv.getContext('2d');
var W=cv.width,H=cv.height;
var BG='{{BG}}',FG='{{FG}}',ACC='{{ACC}}',ACC2='{{ACC2}}';
var AI={{AI_SPEED}},WIN=5,BALL=4.3;
var py=H/2-35,cy=H/2-35,bx,by,bvx,bvy,ps,cs,serving,over,PH=70,PW=10;
function $(id){return document.getElementById(id);}
function hud(){$('ps').textContent=ps;$('cs').textContent=cs;}
function msg(t){$('msg').textContent=t;}
function reset(){ps=0;cs=0;over=false;hud();serve(1);}
function serve(dir){
  serving=true;
  bx=W/2;by=H/2;
  var a=(Math.random()*0.9-0.45);
  bvx=dir*BALL*Math.cos(a);bvy=BALL*Math.sin(a);
  msg(over?'':'Click or Enter to serve');
  draw();
}
function launch(){if(serving&&!over){serving=false;msg('');}}
function step(){
  var i;
  if(!serving&&!over){
    cy+=Math.max(-AI,Math.min(AI,(by-(cy+PH/2))*0.12));
    cy=Math.max(0,Math.min(H-PH,cy));
    bx+=bvx;by+=bvy;
    if(by<7||by>H-7)bvy=-bvy;
    if(bx<14+PW+7&&bvx<0&&by>py-6&&by<py+PH+6){
      var off=(by-(py+PH/2))/(PH/2);
      var sp=Math.min(8,Math.sqrt(bvx*bvx+bvy*bvy)*1.04);
      var a=off*0.9;bvx=Math.cos(a)*sp;bvy=Math.sin(a)*sp;
    }
    if(bx>W-14-PW-7&&bvx>0&&by>cy-6&&by<cy+PH+6){
      var off2=(by-(cy+PH/2))/(PH/2);
      var sp2=Math.min(8,Math.sqrt(bvx*bvx+bvy*bvy)*1.04);
      var a2=off2*0.9;bvx=-Math.cos(a2)*sp2;bvy=Math.sin(a2)*sp2;
    }
    if(bx<-10){cs++;hud();if(cs>=WIN)end(false);else serve(1);}
    if(bx>W+10){ps++;hud();if(ps>=WIN)end(true);else serve(-1);}
  }
  draw();
  requestAnimationFrame(step);
}
function end(won){over=true;
  msg(won?'You win '+ps+'-'+cs+'! Press Enter or Restart.':'CPU wins '+cs+'-'+ps+'. Press Enter or Restart.');}
function draw(){
  var i;
  ctx.fillStyle=BG;ctx.fillRect(0,0,W,H);
  ctx.fillStyle=FG;
  for(i=8;i<H;i+=24)ctx.fillRect(W/2-1,i,2,12);
  ctx.fillStyle=ACC;ctx.fillRect(14,py,PW,PH);
  ctx.fillStyle=ACC2;ctx.fillRect(W-14-PW,cy,PW,PH);
  ctx.fillStyle=FG;ctx.beginPath();ctx.arc(bx,by,7,0,7);ctx.fill();
}
function toY(clientY){
  var r=cv.getBoundingClientRect();
  return (clientY-r.top)*(H/r.height);
}
var keys={};
document.addEventListener('keydown',function(e){
  if(e.key==='Enter'){if(over)reset();else launch();e.preventDefault();return;}
  keys[e.key]=true;
  if(e.key==='w'||e.key==='W'){py=Math.max(0,py-18);e.preventDefault();}
  if(e.key==='s'||e.key==='S'){py=Math.min(H-PH,py+18);e.preventDefault();}
});
document.addEventListener('keyup',function(e){keys[e.key]=false;});
cv.addEventListener('mousemove',function(e){
  py=Math.max(0,Math.min(H-PH,toY(e.clientY)-PH/2));
});
cv.addEventListener('mousedown',launch);
cv.addEventListener('touchstart',function(e){
  launch();
  py=Math.max(0,Math.min(H-PH,toY(e.changedTouches[0].clientY)-PH/2));
  e.preventDefault();
},{passive:false});
cv.addEventListener('touchmove',function(e){
  py=Math.max(0,Math.min(H-PH,toY(e.changedTouches[0].clientY)-PH/2));
  e.preventDefault();
},{passive:false});
$('restart').addEventListener('click',reset);
reset();
requestAnimationFrame(step);"""


def render_pong(c):
    ai = (2.3, 3.1, 4.1)[max(0, min(2, int(c["difficulty"]) - 1))]
    script = PONG_SCRIPT.replace("{{AI_SPEED}}", str(ai))
    pal = themes.palette(c["theme"])
    for key in ("BG", "FG", "ACC", "ACC2"):
        script = script.replace("{{" + key + "}}", pal[key.lower()])
    return themes.shell(c["title"], c["theme"], PONG_BODY, script)


# ── breakout ──────────────────────────────────────────────────────────
BREAKOUT_BODY = """<div class="hud">Score <b id="score">0</b> &middot; Lives <b id="lives">3</b> &middot; Level <b id="level">1</b></div>
<canvas id="g" width="480" height="560"></canvas>
<div class="controls"><button id="restart">Restart</button></div>
<div class="msg" id="msg"></div>
<div class="hint">Mouse / arrows / touch-drag to move &middot; click or Space to launch</div>"""

BREAKOUT_SCRIPT = """var cv=document.getElementById('g'),ctx=cv.getContext('2d');
var W=cv.width,H=cv.height,ROWS={{ROWS}};
var BG='{{BG}}',FG='{{FG}}',ACC='{{ACC}}',ACC2='{{ACC2}}';
var COLS=8,BW=(W-16)/COLS,BH=22,TOP=64;
var px,ball,bricks,score,lives,level,stuck,over,dir;
function $(id){return document.getElementById(id);}
function hud(){$('score').textContent=score;$('lives').textContent=lives;
  $('level').textContent=level;}
function msg(t){$('msg').textContent=t;}
function build(){
  var r,q;
  bricks=[];
  for(r=0;r<ROWS;r++){for(q=0;q<COLS;q++){
    bricks.push({x:8+q*BW,y:TOP+r*BH,alive:true,row:r});}}
}
function reset(){score=0;lives=3;level=1;over=false;build();stick();hud();}
function stick(){
  px=W/2-40;dir={x:0,y:0};stuck=true;
  ball={x:px+40,y:H-46};
  msg('Click or Space to launch');draw();
}
function launch(){
  if(!stuck||over)return;
  stuck=false;msg('');
  var sp=3.4+level*0.4,a=(Math.random()*0.6-0.3);
  dir={x:Math.sin(a)*sp,y:-Math.cos(a)*sp};
}
function step(){
  var i,b;
  if(!stuck&&!over){
    ball.x+=dir.x;ball.y+=dir.y;
    if(ball.x<7||ball.x>W-7)dir.x=-dir.x;
    if(ball.y<7)dir.y=-dir.y;
    if(ball.y>H-40&&ball.y<H-28&&ball.x>px-6&&ball.x<px+86){
      var off=(ball.x-(px+40))/46;
      var sp=Math.sqrt(dir.x*dir.x+dir.y*dir.y);
      var a=off*1.0;
      dir={x:Math.sin(a)*sp,y:-Math.abs(Math.cos(a))*sp};
      ball.y=H-41;
    }
    for(i=0;i<bricks.length;i++){
      b=bricks[i];
      if(!b.alive)continue;
      if(ball.x>b.x-6&&ball.x<b.x+BW+6&&ball.y>b.y-6&&ball.y<b.y+BH+6){
        b.alive=false;score+=10;hud();dir.y=-dir.y;break;
      }
    }
    var left=0;
    for(i=0;i<bricks.length;i++)if(bricks[i].alive)left++;
    if(left===0){level++;score+=100;hud();build();stick();}
    if(ball.y>H+10){
      lives--;hud();
      if(lives<=0){over=true;
        msg('Game over — score '+score+'. Press Enter or Restart.');}
      else stick();
    }
  }
  draw();
  requestAnimationFrame(step);
}
function draw(){
  var i,b;
  ctx.fillStyle=BG;ctx.fillRect(0,0,W,H);
  for(i=0;i<bricks.length;i++){
    b=bricks[i];
    if(!b.alive)continue;
    ctx.fillStyle=(b.row%3===0)?ACC:((b.row%3===1)?ACC2:FG);
    ctx.fillRect(b.x+1,b.y+1,BW-2,BH-2);
  }
  ctx.fillStyle=ACC;ctx.fillRect(px,H-34,80,12);
  ctx.fillStyle=FG;ctx.beginPath();ctx.arc(ball.x,ball.y,7,0,7);ctx.fill();
}
function toX(clientX){
  var r=cv.getBoundingClientRect();
  return (clientX-r.left)*(W/r.width);
}
function movePaddle(x){
  px=Math.max(0,Math.min(W-80,x-40));
  if(stuck)ball.x=px+40;
}
document.addEventListener('keydown',function(e){
  if(e.key===' '){launch();e.preventDefault();}
  else if(e.key==='Enter'&&over){reset();e.preventDefault();}
  else if(e.key==='ArrowLeft'){movePaddle(px+40-22);e.preventDefault();}
  else if(e.key==='ArrowRight'){movePaddle(px+40+22);e.preventDefault();}
});
cv.addEventListener('mousemove',function(e){movePaddle(toX(e.clientX));});
cv.addEventListener('mousedown',launch);
cv.addEventListener('touchstart',function(e){
  launch();movePaddle(toX(e.changedTouches[0].clientX));e.preventDefault();
},{passive:false});
cv.addEventListener('touchmove',function(e){
  movePaddle(toX(e.changedTouches[0].clientX));e.preventDefault();
},{passive:false});
$('restart').addEventListener('click',reset);
reset();
requestAnimationFrame(step);"""


def render_breakout(c):
    script = BREAKOUT_SCRIPT.replace("{{ROWS}}", str(int(c["rows"])))
    pal = themes.palette(c["theme"])
    for key in ("BG", "FG", "ACC", "ACC2"):
        script = script.replace("{{" + key + "}}", pal[key.lower()])
    return themes.shell(c["title"], c["theme"], BREAKOUT_BODY, script)


GAMES = (
    {"id": "snake", "name": "Snake",
     "desc": "Classic growing snake. Eat, avoid walls and yourself.",
     "params": ({"name": "speed", "label": "Speed", "type": "int",
                 "default": 3, "min": 1, "max": 5},),
     "render": render_snake},
    {"id": "pong", "name": "Pong",
     "desc": "You vs the CPU. First to 5 wins.",
     "params": ({"name": "difficulty", "label": "CPU difficulty",
                 "type": "int", "default": 2, "min": 1, "max": 3},),
     "render": render_pong},
    {"id": "breakout", "name": "Breakout",
     "desc": "Smash every brick. 3 lives, endless levels.",
     "params": ({"name": "rows", "label": "Brick rows", "type": "int",
                 "default": 5, "min": 4, "max": 7},),
     "render": render_breakout},
)
