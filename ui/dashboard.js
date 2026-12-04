const $ = s => document.querySelector(s);
const token = location.hash.slice(1) || sessionStorage.getItem("jarvisKey");
if (location.hash) { sessionStorage.setItem("jarvisKey",token); history.replaceState(null,"","/"); }
let view="Tasks", page=0, paused=false, serial=0;
async function api(path,body) {
  const response=await fetch(path,{method:body?"POST":"GET",headers:{Authorization:"Bearer "+token,"Content-Type":"application/json"},body:body?JSON.stringify(body):undefined});
  const data=await response.json();
  if (!response.ok) throw Error(data.message || "Open the dashboard again from the JARVIS tray.");
  return data;
}
function button(label,action) {
  const el=document.createElement("button"); el.textContent=label;
  el.onclick=()=>Promise.resolve(action()).catch(err=>$("#message").textContent=err.message);
  return el;
}
async function status() {
  const s=await api("/status"); paused=s.paused;
  $("#status").textContent=s.state[0].toUpperCase()+s.state.slice(1);
  $("#toggle").textContent=paused?"Resume listening":"Pause listening";$("#toggle").disabled=false;
}
async function load() {
  const generation=++serial, collection=view;
  const data=await api("/records?view="+view+"&page="+page);
  if(generation!==serial)return;
  $("#view").textContent=collection; $("thead").replaceChildren();$("tbody").replaceChildren();
  const head=$("thead").insertRow();
  for(const key of [...data.columns,...(data.editable?["Manage"]:[])]) {
    const h=document.createElement("th");h.textContent=key.replaceAll("_"," ");head.append(h);
  }
  for(const row of data.rows) {
    const tr=$("tbody").insertRow();
    for(const k of data.columns){
      const value=row[k];
      tr.insertCell().textContent=value!=null&&["due","due_at","timestamp","created_at"].includes(k)?new Date(value*1000).toLocaleString():(value??"—");
    }
    if(data.editable){
      const cell=tr.insertCell();
      cell.append(button("Edit",async()=>{const value=prompt("Edit "+data.editable,row[data.editable]);if(value===null)return;
        await api("/change",{op:"edit",view:collection,row,value});await load();}),
        button("Delete",async()=>{if(!confirm("Delete "+collection.toLowerCase()+" record "+row.id+"?"))return;
        await api("/change",{op:"delete",view:collection,row,confirmed:true});await load();}));
    }
  }
  if(!data.rows.length){const cell=$("tbody").insertRow().insertCell();cell.colSpan=head.cells.length;cell.textContent="No records on this page.";}
  $("#page").textContent="Page "+(page+1);$("#prev").disabled=page===0;$("#next").disabled=!data.more;
}
for(const name of ["Tasks","Reminders","Memories","Notes","Study","Actions","Usage"]){
  const b=button(name,async()=>{view=name;page=0;for(const n of $("nav").children)n.setAttribute("aria-current",n===b);await load();});
  b.setAttribute("aria-current",name===view);$("nav").append(b);
}
function bind(selector,fn){$(selector).onclick=()=>fn().catch(e=>$("#message").textContent=e.message);}
bind("#prev",async()=>{page--;await load();});bind("#next",async()=>{page++;await load();});
bind("#diagnostics",async()=>{$("#message").textContent=(await api("/diagnostics")).message;});
bind("#backup",async()=>{$("#message").textContent=(await api("/backup",{})).message;});
bind("#toggle",async()=>{await api(paused?"/resume":"/pause",{});await status();});
Promise.all([load(),status()]).catch(e=>$("#message").textContent=e.message);
setInterval(()=>status().catch(()=>{$("#status").textContent="Disconnected";$("#toggle").disabled=true;}),3000);
