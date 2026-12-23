package oracle;

import com.google.gson.*;
import java.util.*;
import static oracle.Util.*;

/** Oracle's split.py memory planner, without any network or process dependencies. */
final class BorrowPlan {
    static final long GIB=1L<<30;
    static final class Lender {
        final String id;
        final long graphics,ram;
        final boolean gpuOnly,ramFirst,slow;
        Lender(String id,JsonObject mem,boolean slow){
            this.id=id;this.slow=slow;
            long total=bytes(mem,"bytes");
            String kind=str(mem,"kind","");
            if(mem.has("gpuBytes") || mem.has("lentRamBytes")){
                graphics=bytes(mem,"gpuBytes");ram=bytes(mem,"lentRamBytes");
            }else{
                ram="cpu".equals(kind)?total:"gpu+ram".equals(kind)?
                    Math.min(total,bytes(mem,"ramBytes")*7/10):0;
                graphics=total-ram;
            }
            gpuOnly=graphics>0 && ram>0 && bool(mem,"gpuOnly",false);
            ramFirst=ram>0 && bool(mem,"ramFirst",false);
        }
        long usable(){return Math.max(0,graphics*9/10-GIB);}
    }
    static long bytes(JsonObject obj,String key){
        JsonElement n=obj==null?null:obj.get(key);
        if(n==null || !n.isJsonPrimitive() || !n.getAsJsonPrimitive().isNumber())return 0;
        try{return Math.max(0,Math.min(1L<<50,n.getAsBigDecimal().longValueExact()));}
        catch(ArithmeticException | NumberFormatException e){return 0;}
    }
    static long own(JsonObject hardware){
        long best=0;
        if(hardware!=null && hardware.has("gpus") && hardware.get("gpus").isJsonArray())
            for(JsonElement card:hardware.getAsJsonArray("gpus"))
                if(card.isJsonObject())best=Math.max(best,bytes(card.getAsJsonObject(),"vramBytes"));
        return best>0?best:bytes(hardware,"ramBytes")*7/10;
    }
    static long needed(long size){
        return size+Math.min(4*GIB,(long)(size*.15))+GIB;
    }
    static final class Use {
        final Lender lender;
        final boolean gpuOnly;
        Use(Lender l,boolean includeRam){lender=l;gpuOnly=!includeRam && l.gpuOnly;}
        boolean usesRam(){return !gpuOnly && lender.ram>0;}
    }
    final List<Use> uses=new ArrayList<>();
    String fitTarget="";
    private BorrowPlan(){}
    static BorrowPlan choose(String mode,long size,long own,int context,List<Lender> lenders){
        BorrowPlan result=new BorrowPlan();
        long gap=Math.max(0,needed(size)-own);
        boolean all="all".equals(mode) || context==-1 || context>32768;
        if("off".equals(mode) || lenders.isEmpty() || (!all && gap==0))return result;
        List<Lender> sorted=new ArrayList<>(lenders);
        sorted.sort(Comparator.comparing((Lender l)->l.slow).thenComparingLong(l->-l.graphics).thenComparing(l->l.id));
        Map<String,Use> chosen=new LinkedHashMap<>();
        if(!all){
            for(Lender l:sorted)if(l.usable()>=gap && (l.gpuOnly || l.ram==0)){
                chosen.put(l.id,new Use(l,false));break;
            }
            if(chosen.isEmpty())for(Lender l:sorted){
                if(l.graphics==0)continue;
                chosen.put(l.id,new Use(l,false));
                if(capacity(chosen)>=gap)break;
            }
            sorted.sort(Comparator.comparing((Lender l)->l.slow).thenComparingLong(l->-l.ram).thenComparing(l->l.id));
            for(Lender l:sorted){
                if(capacity(chosen)>=gap)break;
                if(l.ram>0)chosen.put(l.id,new Use(l,true));
            }
        }
        if(all || capacity(chosen)<gap)for(Lender l:sorted)chosen.put(l.id,new Use(l,true));
        result.uses.addAll(chosen.values());
        // llama.cpp fills from the back, putting local and quicker devices first.
        result.uses.sort(Comparator.comparing((Use u)->!u.usesRam())
                .thenComparing(u->!(u.usesRam() && u.lender.ramFirst)).thenComparing(u->!u.lender.slow)
                .thenComparingLong(u->u.lender.graphics).thenComparing(u->u.lender.id));
        if(!all && !result.uses.isEmpty()){
            Use first=result.uses.get(0);
            if(first.usesRam() && first.lender.ramFirst && result.uses.stream().filter(Use::usesRam).count()==1){
                long vram=result.uses.stream().mapToLong(u->u.lender.usable()).sum();
                long keep=first.lender.ram-3*GIB-Math.max(0,gap-vram)*3/2;
                if(keep>=GIB)result.fitTarget=(keep>>20)+",1024";
            }
        }
        return result;
    }
    private static long capacity(Map<String,Use> picked){
        long bytes=0;
        for(Use u:picked.values())bytes+=u.lender.usable()+(u.usesRam()?u.lender.ram:0);
        return bytes;
    }
}
