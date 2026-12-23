package oracle;
import com.google.gson.*;
import java.util.concurrent.atomic.*;
import static oracle.Util.*;
public final class WebSearchTest {
    static void check(boolean ok){if(!ok)throw new AssertionError();}
    public static void main(String[] args)throws Exception{
        for(String unsafe:new String[]{"hello","person@example.invalid","see my attachment","C:\\private\\draft","http://localhost/","my screen","line\nline","555 123 4567"})
            check(WebSearch.query(unsafe).isEmpty());
        AtomicBoolean stop=new AtomicBoolean();AtomicInteger calls=new AtomicInteger();
        WebSearch.Fetch fetch=url->{
            calls.incrementAndGet();
            if(url.startsWith("https://www.bing.com/"))
                return "<rss><channel><item><link>https://example.org/blue</link><title>Blue</title><description>Color catalog</description></item></channel></rss>".getBytes("UTF-8");
            JsonArray hits=new JsonArray();
            hits.add(obj("title","Blue whale","snippet","A <b>blue whale</b> is a marine mammal."));
            return GSON.toJson(obj("query",obj("search",hits))).getBytes("UTF-8");
        };
        JsonArray refs=WebSearch.search(WebSearch.query("Search for blue whale marine mammal"),0,stop,fetch);
        check(calls.get()==2 && refs.size()==1 && WebSearch.evidence(refs).contains("blue whale"));
        check(!WebSearch.publicLink("file:///a")&&!WebSearch.publicLink("http://localhost/"));
        stop.set(true);check(WebSearch.search("blue whale",0,stop,fetch).size()==0 && calls.get()==2);
        check(WebSearch.rss("<rss><item><title>Geography</title><link>https://example.org/earth</link><description>Planet Earth</description></item></rss>".getBytes("UTF-8"),0).size()==1);
        System.out.println("Search eligibility, relevance, provider fallback, citations and privacy checks passed.");
    }
}
