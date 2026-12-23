package oracle;

/** Keep the legacy icon build command working with the single SVG master. */
public final class ExportIcons {
    public static void main(String[] args) throws Exception {
        int result=new ProcessBuilder("node","tests/BuildIcons.cjs").inheritIO().start().waitFor();
        if(result!=0)throw new IllegalStateException("Oracle icon export failed.");
    }
}
