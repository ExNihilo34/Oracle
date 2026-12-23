package oracle;
public final class NativeSearchNoticeTest {
    private static void check(boolean ok){if(!ok)throw new AssertionError();}
    public static void main(String[] args){
        String publicWords="look up light houses near Maine";
        String result=NativeSearchNotice.notice(publicWords,true,false,false);
        check(NativeSearchNotice.notice(publicWords,false,true,false).startsWith("Image messages"));
        check(result.endsWith(WebSearch.query(publicWords)) && !result.contains("look up"));
        for(int a=0;a<8;a++)if(a!=1)
            check(!NativeSearchNotice.notice(publicWords,(a&1)!=0,(a&2)!=0,(a&4)!=0).contains("Maine"));
        for(String risky:new String[]{"private meeting","address@example.invalid","Seattle\nSeattle","my document about whales"})
            check(NativeSearchNotice.notice(risky,true,false,false).startsWith("No public"));
        com.google.gson.JsonObject user=Util.obj("role","user","content",publicWords);
        com.google.gson.JsonObject chat=Util.obj("messages",new Object[]{user,Util.obj("role","assistant","content","Reply")});
        check(WebSearch.query(publicWords).equals(NativeSearchNotice.retryTerms(chat)));
        chat.addProperty("projectId","test");check(NativeSearchNotice.retryTerms(chat).isEmpty());
        chat.remove("projectId");chat.getAsJsonArray("messages").get(0).getAsJsonObject().add("images",Util.GSON.toJsonTree(new String[]{"image"}));
        check(NativeSearchNotice.retryTerms(chat).isEmpty());
        StringBuilder b=new StringBuilder();for(int i=0;i<179;i++)b.append("山");
        String q=WebSearch.query(b+"🚲");
        check(q.length()==179 && !Character.isHighSurrogate(q.charAt(178)));
        System.out.println("Exact public terms, attachment and project exclusions, sensitive content and Unicode limits passed.");
    }
}
