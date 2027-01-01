// A ledger of the certified potential along this one proposed drive.
// The lower bound also checks moves absent from this trace.
const clock = data.clock, proofWord = label(data.price.anchor_word);
const limit = data.price.clock_bound_at_direct;
const lower = data.price.clock_lower;
const proofBox = el("div");
proofBox.id = "clock-score";
$("readout").before(proofBox);
const countText = el("div",undefined,"score-math");
countText.id = "score-math";
const hint = el("p");
proofBox.append(countText,hint);
const proof = el("details");
proof.id = "cost-proof";
const heading = el("summary","Why at least "+lower+" clocks?");
const expression = el("p",clock.total+" − "+limit+" × "+clock.tax+" = "+lower,"score-math");
const reason = el("p","One possible alarm sets every unresolved word high. An exact test must distinguish it from every version with one of those words cleared. This gives a lower bound on worst-case cost. Each unresolved word earns its price once. A direct read spends "+clock.tax+" units. The allowance is "+limit+" direct reads.");
const law = el("p","Start at zero. Add the prices earned and a reserve for the controller state, deduct direct spending, then round negative scores up to zero. The two native programs check the price inequalities on every move. Together with the reset rule, they limit the increase to one per clock.");
const view = el("p","The score row follows the proposed drive. The reserve changes rules when "+proofWord+" first earns credit, at edge "+clock.switch+". A quiet prefix can earn credit even without a recorded reading. Only measured responses settle the alarm table.");
proof.append(heading,expression,reason,law,view);
const controls = el("div");
controls.id = "cost-buttons";
function inspectPrice(at) {
  jumpTo(follow,at,true);
  $("scope").scrollIntoView({block:"nearest"});
}
button(controls,"Phase change · "+clock.switch,()=>inspectPrice(clock.switch)).id="switch-edge";
button(controls,"Last edge · "+clock.rows.length,()=>inspectPrice(clock.rows.length)).id="last-edge";
proof.append(controls);
$("plan").append(proof);
function showPrice(row,separator) {
  proofBox.hidden = source!==follow;
  if(proofBox.hidden) return;
  separator();
  row("Score",i=>{
    const value=clock.rows[i-1][5];
    const cell=el("span",value,i===clock.switch ? "mark" : "cost-cell");
    cell.title="After edge "+i+" · score "+value;
    return cell;
  },"record");
  const [state,credit,earned,reserve,used,rank]=clock.rows[edge-1];
  const net=earned+reserve-used*clock.tax;
  countText.textContent=earned+" earned + "+reserve+" reserve − "+used*clock.tax+" spent"+(net<0?" → ":" = ")+rank;
  const word=stepsAt(edge);
  const action=credit===null ? word===null ? "Reset keeps earned credit." : "No new credit." :
    label(word)+" earns "+credit+".";
  const phase=edge<clock.switch ? "Before "+proofWord : edge===clock.switch ? "Phase change on "+proofWord : "After "+proofWord;
  hint.textContent=phase+" · State "+state+" · "+action;
}
function stepsAt(i) { return data.follow[i-1]?.[1] ?? null; }
