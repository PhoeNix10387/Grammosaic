import { expect, it } from "vitest";
import { compareContributions, fractionText, tiles, type Member } from "./contributionReading";

const member = (row:number,key:string,group:string,share:number,category="target"):Member=>({
 row,key,name:key,group,category,share,weight:share,partners:"",stratum:""
});

it("distinguishes leaving two groups from losing two distinct languages",()=>{
 const both=[member(0,"p","left",1/104),member(1,"p","right",1/16)];
 const remaining=[member(2,"q","left",1/2),member(3,"r","right",1/3)];
 expect(compareContributions([...both,...remaining],remaining)).toContain("少了 1 种语言");
 expect(compareContributions(remaining,[remaining[0],{...remaining[1],share:.25}])).toContain("1 项权重改变");
 expect(fractionText(both[0].share)).toBe("1/104");
 expect(fractionText(.434)).toBe("");
});

it("collapses only tiny equal contributions within a category, retaining exact identities",()=>{
 const list=[member(4,"p","a",.01),member(8,"q","a",.01),member(2,"r","a",.01,"other"),
   member(0,"s","a",.02)];
 const compact=tiles(list,150,"target");
 expect(compact.map(b=>b.members.map(m=>m.row))).toEqual([[0],[4,8],[2]]);
 expect(tiles(list,720,"target")).toHaveLength(4);
});
