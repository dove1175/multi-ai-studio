/** Visibility-graph routing for artwork only; never affects provider execution. */
export interface Point { x:number; y:number }
export interface Rect { left:number; top:number; right:number; bottom:number }
export function routeAround(start:Point,end:Point,obstacles:Rect[],size:Point,bounds:Point):Point[] {
  const blocked=obstacles.map((r)=>({left:r.left-size.x/2-2,right:r.right+size.x/2+2,
    top:r.top-2,bottom:r.bottom+size.y+2}));
  const inside=(p:Point,r:Rect)=>p.x>r.left&&p.x<r.right&&p.y>r.top&&p.y<r.bottom;
  const allowed=(p:Point)=>p.x>=size.x/2&&p.x<=bounds.x-size.x/2&&p.y>=size.y&&p.y<=bounds.y&&!blocked.some((r)=>inside(p,r));
  const clear=(a:Point,b:Point)=>!blocked.some((r)=>{
    let lo=0,hi=1;
    for(const [from,delta,min,max] of [[a.x,b.x-a.x,r.left,r.right],[a.y,b.y-a.y,r.top,r.bottom]]) {
      if(Math.abs(delta)<1e-8){if(from<=min||from>=max)return false;continue;}
      const t1=(min-from)/delta,t2=(max-from)/delta;
      lo=Math.max(lo,Math.min(t1,t2));hi=Math.min(hi,Math.max(t1,t2));
      if(lo>=hi)return false;
    }
    return lo<hi&&hi>0&&lo<1;
  });
  const nodes=[start,end,...blocked.flatMap((r)=>[
    {x:r.left-1,y:r.top-1},{x:r.right+1,y:r.top-1},
    {x:r.left-1,y:r.bottom+1},{x:r.right+1,y:r.bottom+1},
  ]).filter(allowed)];
  const distance=nodes.map(()=>Infinity),previous=nodes.map(()=>-1),visited=new Set<number>();distance[0]=0;
  for(let step=0;step<nodes.length;step++) {
    let current=-1;
    for(let i=0;i<nodes.length;i++)if(!visited.has(i)&&(current<0||distance[i]<distance[current]))current=i;
    if(current<0||!Number.isFinite(distance[current]))break;
    if(current===1){const path:Point[]=[];for(let i=1;i>=0;i=previous[i])path.unshift(nodes[i]);return path;}
    visited.add(current);
    for(let next=0;next<nodes.length;next++)if(!visited.has(next)&&clear(nodes[current],nodes[next])) {
      const cost=distance[current]+Math.hypot(nodes[next].x-nodes[current].x,nodes[next].y-nodes[current].y);
      if(cost<distance[next]){distance[next]=cost;previous[next]=current;}
    }
  }
  // A resize may temporarily leave no route. Do not draw a path through a person.
  return [];
}
export function alongPath(path:Point[],fraction:number):Point|undefined {
  const lengths=path.slice(1).map((p,i)=>Math.hypot(p.x-path[i].x,p.y-path[i].y));
  let remaining=lengths.reduce((a,b)=>a+b,0)*Math.max(0,Math.min(1,fraction));
  for(let i=0;i<lengths.length;i++) {
    if(remaining<=lengths[i]){const t=lengths[i]?remaining/lengths[i]:0;return {x:path[i].x+(path[i+1].x-path[i].x)*t,y:path[i].y+(path[i+1].y-path[i].y)*t};}
    remaining-=lengths[i];
  }
  return path.at(-1);
}
