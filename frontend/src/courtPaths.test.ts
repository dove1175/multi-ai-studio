import { expect, it } from 'vitest';
import { alongPath, routeAround } from './courtPaths';
import { homePosition } from './courtAnimation';

it.each([[1844,858,126,181.5,96,120,190],[1290,572,108,111,48,60,124]])(
  '좌석·대기자·왕을 피하는 입퇴청과 보고 경로 (%i×%i)',(width,height,_actorWidth,actorHeight,spriteWidth,spriteHeight,courtyard)=>{
    const unit=Math.min(width/960,height/480),labelHeight=actorHeight-spriteHeight;
    const homes=Array.from({length:10},(_,i)=>({x:width/2+(homePosition(i).x-480)*unit,y:height/2+(homePosition(i).y-240)*unit}));
    const outside=homes.map((_,i)=>({x:(i+.5)*width/10,y:height-6}));
    for(let index=0;index<10;index++){
      const kingWidth=spriteWidth===96?96:64,kingHeight=spriteWidth===96?120:80;
      const king={left:width/2-kingWidth/2, right:width/2+kingWidth/2,top:height/2-42*unit-kingHeight/2,bottom:height/2-42*unit+kingHeight/2+22};
      for(const positions of [homes,outside]){
      const obstacles=[king,...positions.flatMap((v,i)=>i===index?[]:[{left:v.x-spriteWidth/2,right:v.x+spriteWidth/2,top:v.y-actorHeight,bottom:v.y-labelHeight}])];
      const gate={x:width/2,y:height-courtyard+25-labelHeight};
      const home={x:homes[index].x,y:homes[index].y-labelHeight};
      const segments=[[{x:outside[index].x,y:outside[index].y-labelHeight},gate],[gate,home],
        [home,{x:width/2,y:height/2+115*unit-labelHeight}]];
      for(const [start,end] of segments){
        const path=routeAround(start,end,obstacles,{x:spriteWidth,y:spriteHeight},{x:width,y:height});
        expect(path.length,'route for '+index+' '+JSON.stringify([start,end])).toBeGreaterThan(1);
        for(let sample=0;sample<=100;sample++){
          const point=alongPath(path,sample/100)!;
          for(const r of obstacles)expect(
            point.x+spriteWidth/2>r.left&&point.x-spriteWidth/2<r.right&&point.y>r.top&&point.y-spriteHeight<r.bottom,
            `collision for ${index} at ${sample}`,
          ).toBe(false);
        }
      }
      }
    }
  });

it('통로가 막히면 사람을 가로지르는 대체 경로를 만들지 않는다',()=>{
  expect(routeAround({x:20,y:30},{x:80,y:30},[{left:40,top:0,right:60,bottom:100}],{x:10,y:10},{x:100,y:100})).toEqual([]);
});
