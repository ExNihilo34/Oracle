package oracle;

import com.google.gson.*;
import java.util.*;
import static oracle.Util.*;

/** Validated snapshot. In particular a model must be in the local catalog, never a URL or a file. */
final class CouncilPlan {
    static final String[] STYLES={"merge","review","debate","route","triumvirate","magi"};
    static final String[] ROLES={"analyst","creative","skeptic","expert","teacher"};
    static final String[] LENGTHS={"short","normal","long"};
    static String[] defaults(String style){
        switch(style){
            case "review":return new String[]{"expert","skeptic"};
            case "route":return new String[]{"analyst","creative","expert","teacher"};
            case "triumvirate":return new String[]{"builder","reviewer","optimizer"};
            case "magi":return new String[]{"scientist","protector","intuitive"};
            default:return new String[]{"analyst","creative","skeptic"};
        }
    }
    static boolean fixed(String style){return "magi".equals(style)||"triumvirate".equals(style);}
    static boolean usesChair(String style){return !"review".equals(style)&&!"triumvirate".equals(style);}
    static String title(String name){return Character.toUpperCase(name.charAt(0))+name.substring(1);}
    static String roleDescription(String role){
        switch(role){
            case "analyst":return "Check evidence, assumptions, numbers and uncertainties.";
            case "creative":return "Find useful alternatives and overlooked possibilities while staying accurate.";
            case "skeptic":return "Test the strongest claims, point out gaps and look for meaningful risks.";
            case "expert":return "Offer a practical answer built on subject expertise and real constraints.";
            case "teacher":return "Explain in plain language, using a small example if that helps.";
            case "builder":return "Produce and revise an answer that meets the acceptance criteria.";
            case "reviewer":return "Identify genuine defects, risks and practical corrections.";
            case "optimizer":return "Improve clarity and usefulness without losing requirements or safeguards.";
            case "scientist":return "Judge the evidence, reasoning and feasibility.";
            case "protector":return "Judge safety, privacy, reversibility and the person's interests.";
            case "intuitive":return "Judge practical fit, human needs and likely real-world outcomes.";
            default:return "Resolve disagreements using the evidence and deliver the most useful answer.";
        }
    }
    static final class Seat {
        final String role,model,name,modelName;
        Seat(String role,JsonObject model){
            this.role=role;name=title(role);
            this.model=str(model,"id","");
            this.modelName=str(model,"name","Local model");
        }
        JsonObject json(){return obj("role",role,"name",name,"model",model,"modelName",modelName);}
    }

    final String question,style,length;
    final List<Seat> seats=new ArrayList<>();
    final Seat chair;
    final int rounds,fixRounds,deltaRounds,tokens;
    final boolean amend;
    CouncilPlan(JsonObject in,JsonObject models){
        for(String k:in.keySet())if(!k.matches("question|style|length|seats|chair|rounds|fixRounds|deltaRounds|amend"))
            throw new Problem(400,"Unrecognized Council setting.");
        question=str(in,"question","").trim();
        if(question.isEmpty() || question.length()>12000 || question.indexOf('\0')>=0)
            throw new Problem(400,"Enter a Council question of 1 to 12,000 characters.");
        if(Chats.CREDENTIAL.matcher(question).find())throw new Problem(400,"Remove credentials before asking Council.");
        style=option(in,"style",STYLES,"merge");
        length=option(in,"length",LENGTHS,"short");
        tokens="short".equals(length)?320:"normal".equals(length)?768:1536;
        rounds=rounds(in,"rounds",1);
        fixRounds=rounds(in,"fixRounds",1);
        deltaRounds=rounds(in,"deltaRounds",1);
        if(in.has("amend") && (!in.get("amend").isJsonPrimitive()||!in.getAsJsonPrimitive("amend").isBoolean()))
            throw new Problem(400,"Choose whether to amend and vote again.");
        amend=bool(in,"amend",true);
        String[] defaults=defaults(style);
        String current=str(models,"current","");
        JsonArray entries=new JsonArray();
        if(in.has("seats")){
            if(!in.get("seats").isJsonArray())throw new Problem(400,"Choose a list of Council seats.");
            entries=in.getAsJsonArray("seats");
            if(entries.size()<1 || entries.size()>8)throw new Problem(400,"Choose one to eight seats.");
            if(fixed(style) && entries.size()!=3)throw new Problem(400,"This format uses three fixed roles.");
        }else for(String role:defaults)entries.add(obj("role",role));
        for(int i=0;i<entries.size();i++){
            if(!entries.get(i).isJsonObject())throw new Problem(400,"Each seat needs a role and local model.");
            JsonObject item=entries.get(i).getAsJsonObject();
            for(String key:item.keySet())if(!key.equals("role")&&!key.equals("model"))throw new Problem(400,"Unsupported seat setting.");
            String fallback=defaults[i%defaults.length];
            String role=option(item,"role",fixed(style)?new String[]{fallback}:ROLES,fallback);
            seats.add(new Seat(role,model(models,modelId(item,"model",current))));
        }
        chair=usesChair(style)?new Seat("chair",model(models,modelId(in,"chair",current))):seats.get(0);
        for(Seat seat:seats)preflight(model(models,seat.model));
        preflight(model(models,chair.model));
    }
    private void preflight(JsonObject model){
        int space=capacity(model)-LibraryFiles.estimate(question);
        if(space<600)throw new Problem(400,"Shorten the question or increase the context size of the selected models.");
    }
    static int capacity(JsonObject model){
        JsonObject settings=model.has("settings")&&model.get("settings").isJsonObject()?model.getAsJsonObject("settings"):null;
        return Math.min(131072,ChatsHistory.contextSize(model))-LibraryFiles.estimate(str(settings,"systemPrompt",""));
    }
    private static String modelId(JsonObject entry,String key,String fallback){
        if(!entry.has(key))return fallback;
        String chosen=str(entry,key,null);
        if(chosen==null)throw new Problem(400,"Choose a listed local model.");
        return chosen.isEmpty()?fallback:chosen;
    }
    static JsonObject model(JsonObject catalog,String id){
        if(id.isEmpty())throw new Problem(409,"Choose a local model before running Council.");
        for(JsonElement element:catalog.getAsJsonArray("models")){
            JsonObject m=element.getAsJsonObject();
            if(id.equals(str(m,"id","")))return m;
        }
        throw new Problem(404,"A Council model is unavailable. Refresh the model list and choose another.");
    }
    private static String option(JsonObject in,String key,String[] allowed,String fallback){
        String value=in.has(key)?str(in,key,""):fallback;
        if(!Arrays.asList(allowed).contains(value))throw new Problem(400,"Choose a supported Council "+key+".");
        return value;
    }
    private static int rounds(JsonObject in,String key,int fallback){
        int n=in.has(key)?num(in,key,0):fallback;
        if(n<1 || n>3)throw new Problem(400,"Choose one to three rounds.");return n;
    }
    int maxTurns(){
        int n=seats.size();
        switch(style){
            case "review":return Math.max(1,n-1)+2;
            case "debate":return n*(1+rounds)+1;
            case "route":return 2;
            case "triumvirate":return 4+2*(fixRounds+deltaRounds);
            case "magi":return amend?9:5;
            default:return n+1;
        }
    }
    JsonObject configuration(){
        JsonArray seatsJson=new JsonArray();
        for(Seat seat:seats)seatsJson.add(seat.json());
        return obj("style",style,"question",question,"seats",seatsJson,"chair",chair.model,
                "length",length,"rounds",rounds,"fixRounds",fixRounds,"deltaRounds",deltaRounds,"amend",amend);
    }
}
