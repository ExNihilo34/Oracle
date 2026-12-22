package oracle;

import java.awt.Color;
import java.util.*;
import javax.swing.text.*;

/** Plain-text token colors. Never parse markup or run code from a reply. */
final class NativeCode {
    private static final Color WORD=new Color(0x743a88),NUMBER=new Color(0x974323),
            STRING=new Color(0x225b7f),COMMENT=new Color(0x626058);
    private static final Set<String> C=words("class enum interface import package final public private protected static abstract default new extends implements void throws throw case switch break for while do if else return try catch finally continue null true false boolean char short int long float double byte this super const function export async await let var typeof from yield instanceof");
    private static final Set<String> PY=words("import from as def class lambda if elif else and or not in is return pass while for continue break True False None try except finally raise with global nonlocal assert yield async await");
    private static final Set<String> JSON=words("true false null");
    private NativeCode(){}
    private static Set<String> words(String values){return new HashSet<>(Arrays.asList(values.split(" ")));}
    static void apply(StyledDocument doc,String language,String source){
        Set<String> vocabulary;
        switch(language){
            case "java":case "js":case "javascript":case "typescript":case "ts":vocabulary=C;break;
            case "py":case "python":vocabulary=PY;break;
            case "json":vocabulary=JSON;break;
            default:return;
        }
        if(source.length()>18000 || source.length()!=doc.getLength())return;
        int count=0,end=source.length();
        for(int i=0;i<end && count<400;){
            int start=i;
            char c=source.charAt(i++);
            char after=i<end?source.charAt(i):0;
            Color color;
            if(vocabulary==PY && c=='#' || vocabulary==C && c=='/' && after=='/'){
                int newline=source.indexOf('\n',i);i=newline<0?end:newline;color=COMMENT;
            }else if(vocabulary==C && c=='/' && after=='*'){
                int finish=source.indexOf("*/",i+1);i=finish<0?end:finish+2;color=COMMENT;
            }else if(c=='"' || c=='\'' && vocabulary!=JSON || c==96 && vocabulary==C){
                while(i<end){
                    char mark=source.charAt(i++);
                    if(mark=='\\' && i<end)i++;
                    else if(mark==c || mark=='\n')break;
                }
                color=STRING;
            }else if(Character.isDigit(c)){
                while(i<end && (Character.isDigit(source.charAt(i)) || source.charAt(i)=='.'))i++;
                color=NUMBER;
            }else if(Character.isJavaIdentifierStart(c)){
                while(i<end && Character.isJavaIdentifierPart(source.charAt(i)))i++;
                if(i-start>16 || !vocabulary.contains(source.substring(start,i)))continue;
                color=WORD;
            }else continue;
            SimpleAttributeSet style=new SimpleAttributeSet();
            StyleConstants.setForeground(style,color);
            if(color==WORD)StyleConstants.setBold(style,true);
            doc.setCharacterAttributes(start,i-start,style,false);
            count++;
        }
    }
}
