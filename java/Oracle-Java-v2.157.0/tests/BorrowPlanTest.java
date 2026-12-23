package oracle;

import java.util.*;
import static oracle.BorrowPlan.*;
import static oracle.Util.*;

/** Deterministic memory-planning checks. No machines, model files or system queries. */
public final class BorrowPlanTest {
    private static void require(boolean ok,String reason){if(!ok)throw new AssertionError(reason);}
    private static Lender lender(String id,int graphics,int ram,boolean gpuOnly,boolean slow){
        return new Lender(id,obj("bytes",(graphics+ram)*GIB,"gpuBytes",graphics*GIB,"lentRamBytes",ram*GIB,
                "ramFirst",ram>0,"gpuOnly",gpuOnly),slow);
    }
    private static BorrowPlan auto(int gapGiB,Lender... lenders){
        return choose("auto",20*GIB,(24-gapGiB)*GIB,8192,Arrays.asList(lenders));
    }
    private static void order(BorrowPlan result,String... ids){
        require(result.uses.size()==ids.length,"Unexpected helper count");
        for(int i=0;i<ids.length;i++)
            require(result.uses.get(i).lender.id.equals(ids[i]),"Unexpected --rpc order at "+i);
    }
    public static void main(String[] args){
        require(needed(20*GIB)==24*GIB && needed(48*GIB)==53*GIB,"Size overhead and cap");
        require(own(null)==0 && own(obj("ramBytes",10*GIB))==7*GIB,"CPU fallback");
        require(own(obj("ramBytes",32*GIB,"gpus",new Object[]{obj("vramBytes",2*GIB),
                obj("vramBytes",8*GIB),obj("vramBytes",4*GIB)}))==8*GIB,"Largest local GPU");
        require(bytes(obj("n",1.25),"n")==0 && bytes(obj("n",-2),"n")==0 &&
                bytes(obj("n","100"),"n")==0 && bytes(obj("n",Long.MAX_VALUE),"n")==1L<<50,
                "Bounded memory reports");
        Lender apple=new Lender("apple",obj("kind","apple","bytes",10*GIB,"ramBytes",64*GIB),true);
        Lender legacy=new Lender("legacy",obj("kind","gpu+ram","bytes",24*GIB,"ramBytes",20*GIB),false);
        Lender cpu=new Lender("cpu",obj("kind","cpu","bytes",20*GIB,"ramFirst",true),false);
        Lender mixed=lender("mixed",10,16,true,false);
        Lender fast=lender("fast",10,0,false,false);
        require(apple.graphics==10*GIB && apple.ram==0 && apple.usable()==8*GIB,"Unified memory and margin");
        require(legacy.graphics==10*GIB && legacy.ram==14*GIB && !legacy.gpuOnly,"Legacy mixed memory");
        require(cpu.graphics==0 && cpu.ram==20*GIB && !cpu.gpuOnly,"Legacy CPU loan");
        List<Lender> pool=Arrays.asList(mixed,apple,cpu);
        order(choose("off",48*GIB,0,-1,pool));
        order(choose("auto",48*GIB,0,0,Collections.emptyList()));
        order(choose("auto",20*GIB,24*GIB,32768,pool));
        order(choose("auto",20*GIB,24*GIB,32769,pool),"cpu","mixed","apple");
        order(choose("auto",20*GIB,24*GIB,-1,pool),"cpu","mixed","apple");
        BorrowPlan all=choose("all",20*GIB,48*GIB,8192,pool);
        order(all,"cpu","mixed","apple");
        require(all.fitTarget.isEmpty() && all.uses.get(1).usesRam(),"All lenders with no artificial RAM target");
        require(pool.get(0)==mixed && pool.get(1)==apple && pool.get(2)==cpu,"Selection must not mutate inventory");

        order(auto(6,apple,fast),"fast");
        order(auto(6,fast,apple),"fast");
        order(auto(6,lender("small",5,0,false,false),apple),"apple");
        order(auto(6,lender("z",10,0,false,false),lender("a",10,0,false,false)),"a");
        BorrowPlan graphics=auto(8,mixed,apple,cpu);
        order(graphics,"mixed");
        require(graphics.uses.get(0).gpuOnly && !graphics.uses.get(0).usesRam() &&
                graphics.fitTarget.isEmpty(),"Use GPU-only endpoint when graphics are enough");
        BorrowPlan two=auto(12,mixed,apple);
        order(two,"apple","mixed");
        require(two.uses.get(1).gpuOnly && two.fitTarget.isEmpty(),"A GPU-only endpoint has no RAM device");
        BorrowPlan part=auto(10,mixed);
        order(part,"mixed");
        require(part.uses.get(0).usesRam() && !part.uses.get(0).gpuOnly &&
                "10240,1024".equals(part.fitTarget),"16 GiB minus 3 GiB and 1.5 times a 2 GiB shortfall");
        require("8192,1024".equals(auto(6,cpu).fitTarget),"Single known CPU device");
        require(auto(6,legacy).fitTarget.isEmpty(),"No guessed first RAM device on older helpers");
        require(auto(7,lender("one",0,4,false,false),lender("two",0,4,false,true)).fitTarget.isEmpty(),
                "More than one RAM offer");
        BorrowPlan fallback=auto(24,lender("a",0,4,false,true),fast);
        order(fallback,"a","fast");
        require(fallback.fitTarget.isEmpty(),"Under capacity, offer the whole pool");
        System.out.println("Local capacity, context limits, legacy memory, RPC order, GPU selection and RAM targets passed.");
    }
}
