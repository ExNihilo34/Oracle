package oracle;
public final class NativeThinkingTest {
    public static void main(String[] args){
        for(String key:new String[]{"auto","off","low","medium","high"}){
            if(!NativeThinking.label(key).equalsIgnoreCase(key))throw new AssertionError();
        }
        if(!"Auto".equals(NativeThinking.label("not-supported")))throw new AssertionError();
        System.out.println("Thinking options and unknown choice fallback passed.");
    }
}
