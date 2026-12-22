package oracle;

/** Only messages intended for the local user may cross the HTTP boundary. */
final class Problem extends RuntimeException {
    private static final long serialVersionUID = 1L;
    final int code;
    Problem(int code, String message) {
        super(message);
        this.code = code;
    }
}
