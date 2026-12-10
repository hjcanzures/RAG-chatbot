/* ==========================================================================
   Neubie motion — builds the jointed rig + live face inside .neu-launcher,
   then drives expressions, eye tracking, blinking, idle routines, sleep,
   feedback reactions and speech. Pairs with neubie-rig.css. No dependencies.

   const neubie = NeubieMotion.attach(document.querySelector('.neu-widget'), {
     assetBase: '/assets/neubie/',      // folder holding the neubie-l-*.png layers
     // or assets: { head: url, body: url, ... } to give each layer its own URL
     lines: ['Need help with enrollment?'],   // optional idle lines
   });
   neubie.react('answer');   // when a RAG answer arrives
   neubie.face('surprised', 1200);   // any expression, optional duration
   neubie.say('Hello!');

   Reactions: greet wave hello answer like celebrate dance frown goodbye look tap stretch wake
   Faces:     neutral happy wink love surprised sad think sleepy talk curious oops
   Feedback buttons (.neu-feedback__button) get a pop animation automatically
   and, unless feedbackReactions: false, a like/frown reaction. Add
   data-neu-feedback="up" | "down" to be explicit about direction.
   The rig swaps into the launcher only after all its images load; if any
   fail, the existing mascot stays and the motion script switches itself off.
   ========================================================================== */
(function () {
  'use strict';

  var LAYERS = ['leg-left', 'leg-right', 'body', 'arm-left', 'head', 'arm-right'];

  var FACES = {
    neutral:   ['open', 'smile'],
    happy:     ['happy', 'grin'],
    wink:      ['wink', 'smirk'],
    love:      ['heart', 'grin'],
    surprised: ['round', 'o'],
    sad:       ['sad', 'frown'],
    oops:      ['sad', 'wavy'],
    think:     ['think', 'flat'],
    sleepy:    ['closed', 'small'],
    talk:      ['open', 'talk'],
    curious:   ['open', 'smirk']
  };

  var REACTIONS = {          // duration ms, face, face ms
    greet:     [1500, 'happy', 1500],
    wave:      [1500, 'happy', 1500],
    goodbye:   [1500, 'happy', 1300],
    hello:     [800,  'happy', 1400],
    answer:    [750,  'happy', 1100],
    like:      [1050, 'love',  1600],
    celebrate: [2000, 'love',  2000],
    dance:     [2000, 'happy', 2000],
    frown:     [1650, 'sad',   2200],
    look:      [2000, 'curious', 2000],
    tap:       [1600, 'wink',  1600],
    stretch:   [1800, 'surprised', 900],
    wake:      [600,  'surprised', 900]
  };

  var DEFAULT_LINES = [
    'Hi! I’m Neubie 👋',
    'Need help with enrollment?',
    'Ask me about NEU courses!',
    'Looking for tuition info?',
    'I know where the offices are 🏫',
    'Got a question? Tap me!'
  ];

  var uid = 0;

  function faceSVG(id) {
    var heart = 'M0 -7C0 -19 -21 -19 -21 -4C-21 8 -7 16 0 23C7 16 21 8 21 -4C21 -19 0 -19 0 -7Z';
    return '' +
      '<svg class="neu-bot__part neu-face" viewBox="0 0 384 545" aria-hidden="true" focusable="false">' +
      '<defs><filter id="' + id + '" x="-50%" y="-50%" width="200%" height="200%">' +
      '<feGaussianBlur in="SourceAlpha" stdDeviation="5" result="b"/>' +
      '<feFlood flood-color="#3b8bff" flood-opacity=".95"/><feComposite in2="b" operator="in" result="g"/>' +
      '<feGaussianBlur in="SourceAlpha" stdDeviation="1.2" result="b2"/>' +
      '<feFlood flood-color="#9fd0ff"/><feComposite in2="b2" operator="in" result="g2"/>' +
      '<feMerge><feMergeNode in="g"/><feMergeNode in="g"/><feMergeNode in="g2"/><feMergeNode in="SourceGraphic"/></feMerge>' +
      '</filter></defs>' +
      '<g filter="url(#' + id + ')">' +
        '<g class="neu-face__look"><g class="neu-face__eyes">' +
          '<g data-e="open"><rect x="116" y="176" width="36" height="58" rx="18"/><rect x="250" y="176" width="36" height="58" rx="18"/></g>' +
          '<g data-e="happy" class="is-line"><path d="M113 216Q134 184 155 216"/><path d="M247 216Q268 184 289 216"/></g>' +
          '<g data-e="wink"><rect x="116" y="176" width="36" height="58" rx="18" style="stroke-width:0;fill:inherit"/><path class="is-line" d="M247 212Q268 186 289 212" style="fill:none;stroke-width:10"/></g>' +
          '<g data-e="heart"><path transform="translate(134 202) scale(1.15)" d="' + heart + '"/><path transform="translate(268 202) scale(1.15)" d="' + heart + '"/></g>' +
          '<g data-e="round"><circle cx="134" cy="203" r="23"/><circle cx="268" cy="203" r="23"/></g>' +
          '<g data-e="sad"><path d="M114 212L152 197L152 222Q152 236 134 236Q114 236 114 222Z"/><path d="M288 212L250 197L250 222Q250 236 268 236Q288 236 288 222Z"/></g>' +
          '<g data-e="closed" class="is-line"><path d="M114 210Q134 226 154 210"/><path d="M248 210Q268 226 288 210"/></g>' +
          '<g data-e="think"><rect x="116" y="176" width="36" height="58" rx="18"/><rect x="250" y="194" width="36" height="22" rx="11"/></g>' +
        '</g></g>' +
        '<g class="neu-face__mouth-look">' +
          '<path data-m="smile" class="is-line-thin" d="M174 234Q202 260 230 234"/>' +
          '<path data-m="grin" d="M170 231L234 231Q230 266 202 266Q174 266 170 231Z"/>' +
          '<path data-m="smirk" class="is-line-thin" d="M180 242Q208 256 230 232"/>' +
          '<ellipse data-m="o" class="is-line-thin" cx="202" cy="248" rx="10" ry="12"/>' +
          '<path data-m="frown" class="is-line-thin" d="M180 256Q202 236 224 256"/>' +
          '<path data-m="flat" class="is-line-thin" d="M186 248L220 241"/>' +
          '<path data-m="small" class="is-line-thin" d="M195 248L209 248"/>' +
          '<ellipse data-m="talk" cx="202" cy="246" rx="15" ry="10"/>' +
          '<path data-m="wavy" class="is-line-thin" d="M174 250q9 -9 18 0t18 0t18 0"/>' +
        '</g>' +
      '</g></svg>';
  }

  function buildRig(base, assets) {
    assets = assets || {};
    var src = function (n) { return assets[n] || (base + 'neubie-l-' + n + '.png'); };
    var img = function (n, cls) {
      return '<img class="neu-bot__part ' + (cls || '') + '" src="' + src(n) + '" alt="" draggable="false">';
    };
    return '<span class="neu-bot" aria-hidden="true"><span class="neu-bot__rig">' +
      img('leg-left', 'neu-bot__leg neu-bot__leg--left') +
      img('leg-right', 'neu-bot__leg neu-bot__leg--right') +
      img('body', 'neu-bot__torso') +
      img('arm-left', 'neu-bot__arm neu-bot__arm--left') +
      '<span class="neu-bot__part neu-bot__head">' +
        img('antenna', 'neu-bot__antenna') + img('head') + faceSVG('neu-face-glow-' + (++uid)) +
      '</span>' +
      img('arm-right', 'neu-bot__arm neu-bot__arm--right') +
      '</span><span class="neu-bot__fx"></span>' +
      '<span class="neu-bot__zzz"><i>z</i><i>z</i><i>z</i></span></span>';
  }

  function attach(widget, opts) {
    opts = opts || {};
    if (!widget) throw new Error('NeubieMotion: widget element not found');

    var launcher = widget.querySelector('.neu-launcher');
    var face = widget.querySelector('.neu-face');
    var api;

    // Build the rig off-screen and only swap it in once every layer has
    // loaded. If any image fails, the launcher keeps whatever it had.
    function mount() {
      if (!launcher || face || opts.mount === false) return;
      var holder = document.createElement('span');
      holder.innerHTML = buildRig(opts.assetBase || '', opts.assets);
      var rig = holder.firstChild;
      var imgs = Array.prototype.slice.call(rig.querySelectorAll('img'));
      Promise.all(imgs.map(function (im) {
        return new Promise(function (ok, fail) {
          if (im.complete && im.naturalWidth) return ok();
          im.addEventListener('load', ok, { once: true });
          im.addEventListener('error', fail, { once: true });
        });
      })).then(function () {
        launcher.querySelectorAll(':scope > svg, :scope > img').forEach(function (n) { n.remove(); });
        launcher.insertBefore(rig, launcher.firstChild);
        face = rig.querySelector('.neu-face');
        if (opts.onMount) opts.onMount();
      }, function () {
        if (window.console) console.warn('[Neubie] Rig images failed to load; keeping the current mascot.');
        api.stop();
        speech.remove();
        widget.removeAttribute('data-neu-eyes');
        widget.removeAttribute('data-neu-mouth');
        if (opts.onFail) opts.onFail();
      });
    }

    var lines = opts.lines || DEFAULT_LINES;
    var likeLines = opts.likeLines || ['Yay, glad that helped! ✨', 'Thanks! 💙'];
    var downLines = opts.downLines || ['Sorry! I’ll do better.', 'Oops, thanks for telling me.'];
    var idleMin = opts.idleMin || 14000, idleMax = opts.idleMax || 26000;
    var sleepAfter = opts.sleepAfter === undefined ? 60000 : opts.sleepAfter;
    var mq = window.matchMedia ? window.matchMedia('(prefers-reduced-motion: reduce)') : { matches: false };
    var finePointer = window.matchMedia ? window.matchMedia('(hover: hover) and (pointer: fine)').matches : true;

    var speech = widget.querySelector('.neu-speech');
    if (!speech) {
      speech = document.createElement('div');
      speech.className = 'neu-speech';
      speech.setAttribute('aria-hidden', 'true');
      widget.appendChild(speech);
    }

    var t = {};          // timers
    var stopped = false;
    var hovered = false, tempFace = null, lastLine = -1, lastActive = Date.now(), lookLocked = false;

    function clear(k) { clearTimeout(t[k]); clearInterval(t[k]); }
    function has(c) { return widget.classList.contains(c); }
    function setClass(c, on) { if (has(c) !== on) widget.classList.toggle(c, on); }
    function isOpen() { return has('neu-widget--open'); }
    // neu-widget.js parks the attribute on "idle"; treat that as no reaction.
    function reacting() {
      var r = widget.getAttribute('data-neu-reaction');
      return !!r && r !== 'idle';
    }
    function rest() { widget.setAttribute('data-neu-reaction', 'idle'); }
    function reduced() { return mq.matches; }

    /* ---- Face ---- */

    function applyFace(name) {
      var f = FACES[name] || FACES.neutral;
      if (widget.getAttribute('data-neu-eyes') !== f[0]) widget.setAttribute('data-neu-eyes', f[0]);
      if (widget.getAttribute('data-neu-mouth') !== f[1]) widget.setAttribute('data-neu-mouth', f[1]);
    }
    function baseFace() {
      if (has('neu-widget--sleeping')) return 'sleepy';
      if (has('neu-widget--thinking')) return 'think';
      if (has('neu-widget--speaking')) return 'talk';
      if (hovered) return 'happy';
      return 'neutral';
    }
    function refreshFace() {
      if (!tempFace) applyFace(baseFace());
      if (has('neu-widget--thinking')) { lookLocked = true; look(8, -9); }
      else if (lookLocked) { lookLocked = false; look(0, 0); }
    }
    function setFace(name, ms) {
      clear('face');
      tempFace = name;
      applyFace(name);
      t.face = setTimeout(function () { tempFace = null; refreshFace(); }, ms || 1200);
    }

    function look(x, y) {
      widget.style.setProperty('--neu-look-x', x.toFixed(1) + 'px');
      widget.style.setProperty('--neu-look-y', y.toFixed(1) + 'px');
      widget.style.setProperty('--neu-head-look', (x * 0.45).toFixed(2) + 'deg');
    }

    function blink() {
      if (face && !has('neu-widget--sleeping')) {
        face.classList.add('is-blink');
        setTimeout(function () { face.classList.remove('is-blink'); }, 110);
        if (Math.random() < 0.2) {
          setTimeout(function () { face.classList.add('is-blink'); }, 230);
          setTimeout(function () { face.classList.remove('is-blink'); }, 340);
        }
      }
      if (!stopped) t.blink = setTimeout(blink, 2200 + Math.random() * 3800);
    }

    /* ---- Reactions + speech ---- */

    function react(name, ms) {
      if (stopped) return;
      if (has('neu-widget--sleeping') && name !== 'wake') wake(true);
      var r = REACTIONS[name] || [ms || 1200];
      widget.removeAttribute('data-neu-reaction');
      void widget.offsetWidth;
      widget.setAttribute('data-neu-reaction', name);
      clear('react');
      t.react = setTimeout(rest, ms || r[0]);
      if (r[1]) setFace(r[1], r[2]);
    }

    function say(text, ms) {
      if (stopped || isOpen()) return;
      if (has('neu-widget--sleeping')) wake(true);
      clear('speak'); clear('type');
      speech.textContent = '';
      var out = document.createElement('span'), caret = document.createElement('span');
      caret.className = 'neu-speech__caret';
      speech.appendChild(out); speech.appendChild(caret);
      setClass('neu-widget--speaking', true);
      tempFace = null; clear('face'); refreshFace();
      var chars = Array.from(text), i = 0;
      if (reduced()) { out.textContent = text; caret.remove(); }
      else {
        t.type = setInterval(function () {
          out.textContent += chars[i++] || '';
          if (i >= chars.length) { clear('type'); caret.remove(); }
        }, 34);
      }
      t.speak = setTimeout(stopSpeaking, ms || Math.max(2600, chars.length * 34 + 2000));
    }
    function stopSpeaking() {
      clear('speak'); clear('type');
      setClass('neu-widget--speaking', false);
      refreshFace();
    }

    /* ---- Sleep ---- */

    function sleep() {
      if (isOpen() || hovered || has('neu-widget--sleeping')) return;
      stopSpeaking();
      look(0, 2);
      setClass('neu-widget--sleeping', true);
      tempFace = null; refreshFace();
    }
    function wake(quiet) {
      lastActive = Date.now();
      if (!has('neu-widget--sleeping')) return;
      setClass('neu-widget--sleeping', false);
      look(0, 0);
      if (!quiet) react('wake'); else refreshFace();
    }

    /* ---- Idle routines ---- */

    function pick(arr) {
      var n;
      do { n = Math.floor(Math.random() * arr.length); } while (arr.length > 1 && n === lastLine);
      lastLine = n;
      return arr[n];
    }
    function lookAround() {
      react('look');
      var seq = [[-8, 1], [-8, -4], [8, -2], [8, 3], [0, 0]];
      seq.forEach(function (p, k) { setTimeout(function () { if (!hovered) look(p[0], p[1]); }, k * 380); });
    }
    function idleBeat() {
      var quiet = isOpen() || hovered || document.hidden || reduced() ||
        reacting() || has('neu-widget--thinking') ||
        has('neu-widget--speaking') || has('neu-widget--sleeping');
      if (!quiet) {
        var r = Math.random();
        if (r < 0.4) { react('wave'); if (Math.random() < 0.75) setTimeout(function () { say(pick(lines)); }, 350); }
        else if (r < 0.6) lookAround();
        else if (r < 0.75) react('tap');
        else if (r < 0.87) react('stretch');
        else react('dance');
      }
      if (!stopped) t.idle = setTimeout(idleBeat, idleMin + Math.random() * (idleMax - idleMin));
    }
    function sleepCheck() {
      if (sleepAfter && !isOpen() && !hovered && !document.hidden && Date.now() - lastActive > sleepAfter) sleep();
      if (!stopped) t.sleep = setTimeout(sleepCheck, 3000);
    }

    /* ---- Pointer: eye tracking, hover, press ---- */

    var raf = 0, px = 0, py = 0;
    function onMove(e) {
      if (has('neu-widget--sleeping')) wake();
      lastActive = Date.now();
      if (!finePointer || isOpen() || lookLocked || reduced() || !launcher) return;
      px = e.clientX; py = e.clientY;
      if (raf) return;
      raf = requestAnimationFrame(function () {
        raf = 0;
        var r = launcher.getBoundingClientRect();
        var dx = px - (r.left + r.width * 0.5), dy = py - (r.top + r.height * 0.35);
        var clamp = function (v) { return Math.max(-1, Math.min(1, v)); };
        look(clamp(dx / 260) * 9, clamp(dy / 260) * 7);
        clear('lookReset');
        t.lookReset = setTimeout(function () { if (!lookLocked) look(0, 0); }, 2500);
      });
    }
    document.addEventListener('pointermove', onMove, { passive: true });

    if (launcher) {
      launcher.addEventListener('pointerenter', function () {
        hovered = true; wake();
        setFace('wink', 650);
      });
      launcher.addEventListener('pointerleave', function () {
        hovered = false; launcher.classList.remove('is-pressed'); refreshFace();
      });
      launcher.addEventListener('pointerdown', function () {
        launcher.classList.add('is-pressed');
        stopSpeaking(); wake(true);
        setFace('surprised', 500);
      });
      ['pointerup', 'pointercancel'].forEach(function (ev) {
        launcher.addEventListener(ev, function () { launcher.classList.remove('is-pressed'); });
      });
    }

    /* ---- Feedback buttons ---- */

    widget.addEventListener('click', function (e) {
      var btn = e.target.closest && e.target.closest('.neu-feedback__button');
      if (!btn || !widget.contains(btn)) return;
      var dir = btn.getAttribute('data-neu-feedback');
      if (!dir) {
        var label = (btn.getAttribute('aria-label') || '') + ' ' + (btn.title || '');
        dir = /down|not|unhelpful|dislike|bad|wrong/i.test(label) ? 'down' : 'up';
      }
      setTimeout(function () {
        if (btn.getAttribute('aria-pressed') === 'false') return;
        btn.classList.remove('is-popping', 'is-down');
        void btn.offsetWidth;
        btn.classList.add('is-popping');
        if (dir === 'down') btn.classList.add('is-down');
        setTimeout(function () { btn.classList.remove('is-popping', 'is-down'); }, 500);
        if (opts.feedbackReactions === false) return;   // host widget reacts itself
        react(dir === 'down' ? 'frown' : 'like');
        if (!isOpen()) say(pick(dir === 'down' ? downLines : likeLines), 2600);
      }, 0);
    });

    /* ---- Keep the face in sync with the widget's own state classes ---- */

    var prevOpen = isOpen(), prevThinking = has('neu-widget--thinking');
    new MutationObserver(function () {
      var open = isOpen(), thinking = has('neu-widget--thinking');
      if (open && !prevOpen) { stopSpeaking(); wake(true); look(0, 0); }
      if (open !== prevOpen || thinking !== prevThinking) refreshFace();
      prevOpen = open; prevThinking = thinking;
    }).observe(widget, { attributes: true, attributeFilter: ['class'] });

    document.addEventListener('visibilitychange', function () { if (document.hidden) stopSpeaking(); });

    /* ---- Start ---- */

    if (!widget.hasAttribute('data-neu-reaction')) rest();
    applyFace('neutral');
    t.blink = setTimeout(blink, 1800);
    t.idle = setTimeout(idleBeat, idleMin + Math.random() * (idleMax - idleMin));
    t.sleep = setTimeout(sleepCheck, 3000);
    if (opts.greet !== false) {
      setTimeout(function () { if (!isOpen()) { react('greet'); say(lines[0]); } }, opts.greetDelay || 1200);
    }

    api = {
      react: react,
      say: say,
      face: setFace,
      look: look,
      sleep: sleep,
      wake: function () { wake(); },
      stop: function () { stopped = true; Object.keys(t).forEach(clear); stopSpeaking(); }
    };
    mount();
    return api;
  }

  window.NeubieMotion = { attach: attach, layers: LAYERS };
})();
