// A small SVG chessboard: render a FEN, click a piece, click a destination.
// Legal moves come from the server as {"e2": ["e4","e3"], ...}; no chess logic lives in the browser.
const Board = (() => {
  const GLYPH = { k: "\u265A", q: "\u265B", r: "\u265C", b: "\u265D", n: "\u265E", p: "\u265F" };
  const NS = "http://www.w3.org/2000/svg";
  const el = (tag, attrs = {}) => { const e = document.createElementNS(NS, tag); for (const k in attrs) e.setAttribute(k, attrs[k]); return e; };

  function parseFen(fen) {
    const rows = fen.split(" ")[0].split("/"), grid = {};
    rows.forEach((row, r) => { let f = 0; for (const ch of row) {
      if (/\d/.test(ch)) f += +ch; else { grid["abcdefgh"[f] + (8 - r)] = ch; f++; } } });
    return grid;
  }

  // opts: { fen, orientation: "white"|"black", legal: {from:[to,...]}, onMove(uci), interactive }
  function create(opts) {
    const svg = el("svg", { viewBox: "0 0 80 80", class: "board" });
    const state = { selected: null, marks: {}, ...opts };
    const flip = state.orientation === "black";

    function pos(sq) {
      const f = "abcdefgh".indexOf(sq[0]), r = +sq[1] - 1;
      return flip ? [(7 - f) * 10, r * 10] : [f * 10, (7 - r) * 10];
    }
    function draw() {
      svg.replaceChildren();
      const grid = parseFen(state.fen);
      for (let f = 0; f < 8; f++) for (let r = 1; r <= 8; r++) {
        const sq = "abcdefgh"[f] + r, [x, y] = pos(sq);
        let cls = (f + r) % 2 === 0 ? "sq-d" : "sq-l";
        const rect = el("rect", { x, y, width: 10, height: 10, class: cls });
        if (state.selected === sq) rect.classList.add("sq-sel");
        if (state.marks[sq]) rect.classList.add(state.marks[sq]);
        rect.dataset.sq = sq;
        svg.appendChild(rect);
        if (state.selected && (state.legal[state.selected] || []).some(t => t.slice(0, 2) === sq)) {
          svg.appendChild(el("circle", { cx: x + 5, cy: y + 5, r: grid[sq] ? 4.6 : 1.8, class: "sq-hint", "pointer-events": "none" }));
        }
      }
      for (const sq in grid) {
        const p = grid[sq], [x, y] = pos(sq), white = p === p.toUpperCase();
        const t = el("text", { x: x + 5, y: y + 7.6, "font-size": 8.4, class: "piece " + (white ? "w" : "b") });
        t.textContent = GLYPH[p.toLowerCase()] + "\uFE0E";
        svg.appendChild(t);
      }
      const files = flip ? "hgfedcba" : "abcdefgh";
      for (let i = 0; i < 8; i++) {
        const a = el("text", { x: i * 10 + 8.2, y: 79.2, class: "coord" }); a.textContent = files[i]; svg.appendChild(a);
        const b = el("text", { x: 0.8, y: i * 10 + 3.2, class: "coord" }); b.textContent = flip ? i + 1 : 8 - i; svg.appendChild(b);
      }
    }
    svg.addEventListener("click", (ev) => {
      if (!state.interactive) return;
      const sq = ev.target.dataset && ev.target.dataset.sq; if (!sq) return;
      if (state.selected && (state.legal[state.selected] || []).some(t => t.slice(0, 2) === sq)) {
        const dests = state.legal[state.selected].filter(t => t.slice(0, 2) === sq);
        const promo = dests.find(t => t.length === 3 && t[2] === "q");
        const uci = state.selected + (promo ? promo : dests[0]);
        state.selected = null; draw(); state.onMove && state.onMove(uci);
      } else {
        state.selected = state.legal[sq] ? sq : null; draw();
      }
    });
    draw();
    return {
      svg,
      mark(sq, cls) { state.marks[sq] = cls; draw(); },
      lock() { state.interactive = false; state.selected = null; draw(); },
      setFen(fen, legal) { state.fen = fen; state.legal = legal || {}; state.marks = {}; state.selected = null; state.interactive = true; draw(); },
    };
  }
  return { create };
})();
