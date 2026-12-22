package oracle;

import java.util.*;
import java.util.regex.*;
import static oracle.CouncilPlan.Seat;

/** Explicit call order and decision rules. No model chooses a tool, URL, filename or executable. */
final class CouncilStyles {
    private final CouncilRun session;
    private final CouncilPlan config;
    private final List<Seat> seats;
    private static final Pattern ROUTE=Pattern.compile("(?i)^(?:seat\\s*[:#]?\\s*)?([1-8])(?:\\s|[.:,)-]|$)");
    private static final Pattern VOTE=Pattern.compile("(?i)^(APPROVE|DENY)[ ,:|\\-]+(ROUTINE|CONSEQUENTIAL|CRITICAL)\\s*[.!]?$");
    private static final String REVIEW="Start with PASS or REVISE on its own line. Then give concrete findings and fixes. "
            +"Pass only if the proposed work meets the stated checks. Do not rewrite it.";

    CouncilStyles(CouncilRun session){this.session=session;config=session.plan;seats=config.seats;}
    String run()throws Exception{
        switch(config.style){
            case "merge":return combine(false);
            case "review":return review();
            case "debate":return combine(true);
            case "route":return route();
            case "triumvirate":return build();
            case "magi":return vote();
            default:throw new AssertionError();
        }
    }
    private String ask(Seat seat,String phase,String goal,String... notes)throws Exception{
        return session.ask(seat,phase,goal,false,Arrays.asList(notes));
    }
    private String finish(Seat seat,String goal,List<String> notes)throws Exception{
        return session.ask(seat,"Final answer",goal,true,notes);
    }
    private String combine(boolean debate)throws Exception{
        List<String> material=Collections.emptyList();
        for(int round=0;round<=(debate?config.rounds:0);round++){
            List<String> next=new ArrayList<>();
            for(int i=0;i<seats.size();i++){
                Seat seat=seats.get(i);
                String phase=round==0?"Independent view":"Debate "+round;
                String goal=round==0?"Answer independently from your assigned perspective. State any important caveat.":
                        "Read all responses from the previous round. Your own response is note "+(i+1)+
                        ". Revise your answer to address the strongest counterargument. Retain justified disagreement.";
                next.add(seat.name+": "+session.ask(seat,phase,goal,false,material));
            }
            // No participant sees a later participant's revision until the next complete round.
            material=next;
        }
        return finish(config.chair,"Combine the strongest supported ideas into a single practical answer. "
                +"Resolve conflicts and clearly flag material uncertainty or disagreement.",material);
    }
    private String review()throws Exception{
        Seat writer=seats.get(0);
        String draft=ask(writer,"Draft","Write a complete first answer that can be checked by a reviewer.");
        List<String> notes=new ArrayList<>();
        notes.add("Draft: "+draft);
        for(int i=seats.size()==1?0:1;i<seats.size();i++){
            Seat critic=seats.get(i);
            notes.add(critic.name+" review: "+ask(critic,"Critique","Find the most important factual or practical weakness in this draft. "
                    +"Suggest specific corrections and identify what to retain.",draft));
        }
        return finish(writer,"Revise your draft using valid criticisms. Correct errors, keep sound details and respond directly.",notes);
    }
    private String route()throws Exception{
        StringBuilder menu=new StringBuilder();
        for(int i=0;i<seats.size();i++){
            Seat seat=seats.get(i);
            menu.append(i+1).append(". ").append(seat.name).append(" — ").append(CouncilPlan.roleDescription(seat.role)).append('\n');
        }
        String choice=ask(config.chair,"Select a seat","Pick the single best perspective. Begin with its number on a line by itself. "
                +"Then give one short reason. Choose only from the numbered options.",menu.toString());
        Matcher match=ROUTE.matcher(firstLine(choice));
        int which=match.find()?Integer.parseInt(match.group(1)):0;
        if(which==0 || which>seats.size()){
            which=1;session.note("The chair did not choose a valid seat. The first seat answered.");
        }else session.note("The chair selected seat "+which+" · "+seats.get(which-1).name+".");
        return finish(seats.get(which-1),"Answer from your assigned perspective, explaining important assumptions.",Collections.emptyList());
    }
    private static String firstLine(String answer){
        int end=answer.indexOf('\n');
        return (end<0?answer:answer.substring(0,end)).replaceAll("[*_#\u0060]","").trim();
    }
    private static boolean passed(String verdict){return firstLine(verdict).matches("(?i)PASS[.!]?");}
    private String build()throws Exception{
        Seat builder=seats.get(0),reviewer=seats.get(1),optimizer=seats.get(2);
        String contract=ask(reviewer,"Checks","List the essential tests for a good answer, practical constraints and hard-to-reverse decisions. No test has been run.");
        String work=ask(builder,"Build","Produce an answer meeting the checks. Include significant assumptions.",contract);
        String review=ask(reviewer,"Review",REVIEW,contract,work);
        for(int i=1;i<=config.fixRounds && !passed(review);i++){
            work=ask(builder,"Revision "+i,"Repair the draft using the findings. Preserve correct work and meet the criteria.",contract,work,review);
            review=ask(reviewer,"Recheck "+i,REVIEW,contract,work);
        }
        if(passed(review)){
            String feedback="";
            for(int i=1;i<=config.deltaRounds;i++){
                String improved=ask(optimizer,"Optimization "+i,"Improve the approved draft where possible. Preserve requirements and safeguards. "
                        +"Return a full revised answer.",contract,work,feedback.isEmpty()?"No prior change review.":feedback);
                feedback=ask(reviewer,"Change review "+i,REVIEW+" Review only changes in the last draft compared with the approved one.",contract,work,improved);
                if(passed(feedback)){work=improved;review=feedback;break;}
            }
            if(!passed(feedback))session.note("Optimization did not pass review. The approved draft was retained.");
        }else session.note("Review did not pass. Optimization was skipped and unresolved findings were sent to the builder.");
        return finish(builder,"Deliver the best reviewed version. "+(passed(review)?"":"Clearly identify unresolved review findings. ")
                +"Include assumptions, decisions still up to the person, and checks before irreversible action. No tests were executed.",
                Arrays.asList(contract,work,review));
    }
    private String vote()throws Exception{
        String proposal=ask(config.chair,"Proposal","Propose a useful, safe response that three judges can assess.");
        for(int round=1;round<=2;round++){
            int approvals=0;boolean critical=false;
            List<String> notes=new ArrayList<>();
            notes.add("Proposal: "+proposal);
            for(Seat seat:seats){
                String response=ask(seat,"Vote "+round,"Judge the proposal independently by your role. On line one output exactly "
                        +"APPROVE or DENY followed by one space and ROUTINE, CONSEQUENTIAL or CRITICAL. "
                        +"Use CRITICAL for high-stakes or irreversible consequences. On the next line explain your verdict and any required change.",proposal);
                Matcher vote=VOTE.matcher(firstLine(response));
                boolean valid=vote.matches();
                if(valid && "approve".equalsIgnoreCase(vote.group(1)))approvals++;
                if(!valid || "critical".equalsIgnoreCase(vote.group(2)))critical=true;
                if(!valid)session.note(seat.name+" gave an unclear vote. It counted as a critical objection.");
                notes.add(seat.name+": "+response);
            }
            int needed=critical?3:2;
            session.note("Vote "+round+" · "+approvals+" of 3 approved. "+needed+" required.");
            if(approvals>=needed)return finish(config.chair,"Deliver the approved proposal with remaining caveats. "
                    +"Do not portray simulated votes as independent verification.",notes);
            if(round==1 && config.amend){
                proposal=session.ask(config.chair,"Amendment","Revise the proposal to address the judges’ objections, using a safer alternative as needed.",false,notes);
            }else{
                // A failed vote is binding. Do not ask the chair to regenerate the rejected recommendation.
                return "The Council did not approve the proposal. "+approvals+" of 3 voted in favor and "+needed+
                        " were required. Review the judges’ objections in Discussion before proceeding.";
            }
        }
        throw new AssertionError();
    }
}
