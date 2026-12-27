// Exhaustive model for the fixed two-gate mailbox grammar.
// Each mask bit is one settled assignment of full, put, take in that order.
const Trial = (() => {
  const pins = ["probe[0]", "probe[1]", "probe[2]"];
  const signed = [...pins, ...pins.map(name => "~" + name)];
  const bits = [240, 204, 170, 15, 51, 85];
  const golden = [1,5,0,1,3,6,0,1];
  const defaults = [2,0,3,2];

  function* programs() {
    for (const en of [0,1])
      for (let a = 0; a < 6; a++)
        for (let b = 0; b < 6; b++)
          for (let c = 0; c < 6; c++)
            for (let k = 0; k < 4; k++)
              for (const root of [5,6])
                for (const reset of [0,1])
                  for (const store of [0,1])
                    yield [en,a,b,c,k,root,reset,store];
  }

  function logic(code) {
    const [en,a,b,c,k,root,reset,store] = code;
    const first = bits[a] & bits[b];
    const second = bits[c] & (k === 3 ? first : bits[k]);
    const alarms = en ? (root === 5 ? first : second) : 0;
    // When no alarm is possible, the assignment on alarm is unobservable.
    const key = [en,alarms,reset,alarms ? store : 0].join("/");
    return {en,alarms,reset,store,key};
  }

  function print(code, t) {
    const [en,a,b,c,k,root,reset,store] = code;
    return t.open + en + t.first + signed[a] + t.and + signed[b] +
      t.second + signed[c] + t.and + (k === 3 ? "gate_5" : pins[k]) +
      t.alarm + root + t.clear + reset + t.set + store + t.end;
  }

  function recognize(source, t) {
    // No source is executed. Only byte-identical members of the family enter.
    if (source.length > 720 || !source.startsWith(t.open) || !source.endsWith(t.end)) return null;
    for (const code of programs()) if (print(code,t) === source) return code;
    return null;
  }

  const reference = logic(golden);
  const byKey = new Map();
  for (const code of programs()) {
    const model = logic(code);
    let group = byKey.get(model.key);
    if (!group) {
      group = {...model, codes:[]};
      byKey.set(model.key, group);
    }
    group.codes.push(code);
  }
  const family = [...byKey.values()];
  const distance = code => code.reduce((n,x,i) => n + (x !== golden[i]), 0);
  for (const group of family) group.codes.sort((a,b) => distance(a) - distance(b));
  const good = byKey.get(reference.key);
  const early = [1,5,0,1,0,6,0,1];
  const swapped = [1,0,5,1,3,6,0,1];

  function drive(commands) {
    const edges = [{clear:1, put:0, take:0, full:null, drop:0, name:"Clear"}];
    let full = 0;
    for (const cmd of commands) {
      const put = cmd >> 1, take = cmd & 1;
      const drop = +(put && full && !take);
      const name = drop ? "Block" : put ? (full ? "Replace" : "Fill") :
        take ? (full ? "Read" : "Empty") : (full ? "Hold" : "Idle");
      edges.push({clear:0, put, take, full, drop, name});
      full = +(put || (full && !take));
    }
    return edges;
  }

  function run(model, edges) {
    let sticky = 0, word = 0;
    const alarms = [], levels = [];
    edges.forEach(({clear,full,put,take},i) => {
      const row = 4 * full + 2 * put + take;
      const alarm = clear ? 0 : ((model.alarms >> row) & 1);
      sticky = clear ? model.reset : alarm ? model.store : sticky;
      alarms.push(alarm);
      levels.push(sticky);
      word |= sticky << i;
    });
    return {word, alarms, levels};
  }

  function simulate(commands) {
    const edges = drive(commands);
    const target = run(reference, edges);
    const others = family.filter(group => group.key !== reference.key).map(group => {
      const seen = run(group, edges);
      return {group, diff:target.word ^ seen.word};
    });
    return {edges,target,others};
  }

  function count({others}, mask) {
    return others.reduce((n,{group,diff}) => n + (mask & diff ? 0 : group.codes.length), good.codes.length);
  }

  function indices(mask) {
    return [0,1,2,3,4].filter(i => mask & (1 << i));
  }

  // Find a smallest augmentation of the current readings. Prefer the
  // one excluding the most programs when only its first reading is added.
  function augment(sim, mask) {
    let best = null;
    for (let extra = 0; extra < (1 << sim.edges.length); extra++) {
      if (extra & mask || count(sim, mask | extra) !== good.codes.length) continue;
      const reads = indices(extra);
      if (best && reads.length > best.length) continue;
      const cost = i => count(sim, mask | (1 << i));
      reads.sort((a,b) => cost(a) - cost(b));
      if (!best || reads.length < best.length || (reads.length && cost(reads[0]) < cost(best[0]))) {
        best = reads;
      }
    }
    return best;
  }

  function candidates({others}, mask) {
    const sets = others.filter(({diff}) => !(diff & mask)).map(({group}) => group);
    if (!sets.length) return [swapped, ...good.codes.filter(c => c.join() !== swapped.join() && distance(c))];
    // Pick one close alternative per behavior, preferring the early alarm.
    const preferred = logic(early).key;
    sets.sort((a,b) => (b.key === preferred) - (a.key === preferred) ||
      distance(a.codes[0]) - distance(b.codes[0]));
    return sets.map(group => group.key === preferred ? early : group.codes[0]);
  }

  // A drive that fails with every edge observed also fails with any
  // subset. Keep just the complete drives for subsequent input edits.
  let completeDrives;
  function searchDrives() {
    const found = [];
    for (let id = 0; id < 256; id++) {
      const choice = [0,1,2,3].map(i => (id >> (2 * i)) & 3);
      const sim = simulate(choice);
      if (count(sim,31) === good.codes.length) found.push({choice,sim});
    }
    return found;
  }

  function repair(commands, mask) {
    completeDrives ??= searchDrives();
    let best = null;
    for (const {choice,sim} of completeDrives) {
      const changes = choice.reduce((n,x,i) => n + (x !== commands[i]), 0);
      if (best && changes > best.changes) continue;
      const more = augment(sim,mask);
      if (!best || changes < best.changes || more.length < best.more.length) {
        best = {commands:[...choice],changes,more};
      }
    }
    return best;
  }
  return {golden, early, swapped, defaults, programs, logic, print, recognize,
    family, good, drive, run, simulate, count, indices, augment, candidates, repair};
})();
