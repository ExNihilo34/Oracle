package com.exnihilo34.oracle.core

import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.flow
import kotlinx.coroutines.flow.flowOn
import kotlinx.coroutines.suspendCancellableCoroutine
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonNull
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import okhttp3.Call
import okhttp3.Callback
import okhttp3.MediaType
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.RequestBody
import okhttp3.RequestBody.Companion.toRequestBody
import okhttp3.Response
import okio.BufferedSink
import okio.source
import java.io.File
import java.io.IOException
import java.util.concurrent.TimeUnit
import javax.net.ssl.SSLException
import kotlin.coroutines.resume
import kotlin.coroutines.resumeWithException

/** Errors shown to the person, in plain English. */
sealed class ApiError(message: String) : Exception(message) {
    object Unreachable : ApiError("Can't reach your PC. Is it on and awake, Oracle running and Tailscale on (on the PC and on this phone)?")
    object Insecure : ApiError("This phone couldn't make a secure connection to that address. Use the https:// address shown in Oracle → Settings → Connect iPhone (it works for Android too).")
    object Unauthorized : ApiError("Oracle on your PC doesn't recognise this phone anymore. Pair it again with a new code.")
    object InvalidAddress : ApiError("That doesn't look like a server address. It usually looks like https://your-pc.tailnet.ts.net")
    object InvalidResponse : ApiError("Oracle sent an answer this app doesn't understand. Make sure Oracle on your PC is up to date.")
    class Server(val status: Int, val text: String) :
        ApiError(text.ifEmpty { "Something went wrong on your PC. Please try again in a moment." })

    val statusCode: Int? get() = (this as? Server)?.status
}

fun Throwable.statusCode(): Int? = (this as? ApiError)?.statusCode

/** Builds a JSON body; null values are left out. */
fun body(vararg pairs: Pair<String, Any?>): JsonObject = JsonObject(pairs.mapNotNull { (k, v) -> toJson(v)?.let { k to it } }.toMap())

private fun toJson(v: Any?): JsonElement? = when (v) {
    null -> null
    is JsonElement -> v
    is String -> JsonPrimitive(v)
    is Boolean -> JsonPrimitive(v)
    is Number -> JsonPrimitive(v)
    is List<*> -> JsonArray(v.mapNotNull { toJson(it) })
    is Map<*, *> -> JsonObject(v.entries.mapNotNull { (k, x) -> toJson(x)?.let { k.toString() to it } }.toMap())
    else -> JsonPrimitive(v.toString())
}

/** An explicit JSON null (the reaction route takes `"value": null` to take a reaction back). */
val NULL: JsonElement = JsonNull

/**
 * Talks to the Oracle server (docs/API.md) with `Authorization: Bearer <token>`. Cookies are never
 * kept (OkHttp keeps none by default): the token is the only credential.
 */
class ApiClient(val baseUrl: String, val token: String?, userAgent: String = "OracleAndroid") {
    private val json: MediaType = "application/json".toMediaType()

    private val client: OkHttpClient = OkHttpClient.Builder()
        .connectTimeout(15, TimeUnit.SECONDS)
        .readTimeout(30, TimeUnit.SECONDS)
        .writeTimeout(30, TimeUnit.SECONDS)
        .retryOnConnectionFailure(true)
        .addInterceptor { chain ->
            val req = chain.request().newBuilder().header("User-Agent", userAgent).build()
            chain.proceed(req)
        }
        .build()

    /** Event streams stay open; the server sends a ping every 20 s. */
    private val streamClient: OkHttpClient = client.newBuilder().readTimeout(75, TimeUnit.SECONDS).build()

    private val longClient: OkHttpClient = client.newBuilder().readTimeout(300, TimeUnit.SECONDS).writeTimeout(300, TimeUnit.SECONDS).build()

    private fun request(method: String, path: String, body: RequestBody?, accept: String = "application/json"): Request {
        val url = baseUrl.trimEnd('/') + path
        val builder = try {
            Request.Builder().url(url)
        } catch (_: IllegalArgumentException) {
            throw ApiError.InvalidAddress
        }
        builder.header("Accept", accept)
        if (!token.isNullOrEmpty()) builder.header("Authorization", "Bearer $token")
        builder.method(method, body)
        return builder.build()
    }

    private fun jsonBody(method: String, body: JsonElement?): RequestBody? {
        if (method == "GET") return null
        return (body?.toString() ?: "{}").toRequestBody(json)
    }

    /** GET and parse. Retries once after a pause when the PC can't be reached. */
    suspend fun get(path: String): JsonElement = try {
        parse(perform("GET", path, null))
    } catch (e: ApiError.Unreachable) {
        delay(800)
        parse(perform("GET", path, null))
    }

    suspend fun getObject(path: String): JsonObject = get(path) as? JsonObject ?: throw ApiError.InvalidResponse

    suspend fun getList(path: String): JsonArray = get(path) as? JsonArray ?: throw ApiError.InvalidResponse

    /** Sends a JSON body (`{}` when null) and parses the JSON answer. */
    suspend fun send(method: String, path: String, body: JsonElement? = null, timeoutLong: Boolean = false): JsonElement =
        parse(perform(method, path, jsonBody(method, body ?: JsonObject(emptyMap())), long = timeoutLong))

    suspend fun sendObject(method: String, path: String, body: JsonElement? = null): JsonObject =
        send(method, path, body) as? JsonObject ?: throw ApiError.InvalidResponse

    /** Sends and ignores the answer. */
    suspend fun call(method: String, path: String, body: JsonElement? = null) {
        perform(method, path, jsonBody(method, body ?: JsonObject(emptyMap())))
    }

    /** Sends a JSON body and returns the answer's bytes (POST /api/speech answers with a WAV file). */
    suspend fun bytes(method: String, path: String, body: JsonElement, accept: String): ByteArray =
        performBytes(request(method, path, jsonBody(method, body), accept), client)

    /** Sends a large JSON body kept in a file, reporting how much went out (0..1). */
    suspend fun upload(path: String, file: File, progress: (Double) -> Unit): JsonObject {
        val total = file.length()
        val requestBody = object : RequestBody() {
            override fun contentType() = json
            override fun contentLength() = total
            override fun writeTo(sink: BufferedSink) {
                file.source().use { source ->
                    var sent = 0L
                    val buffer = okio.Buffer()
                    while (true) {
                        val read = source.read(buffer, 64 * 1024)
                        if (read < 0) break
                        sink.write(buffer, read)
                        sent += read
                        progress(if (total > 0) sent.toDouble() / total else 1.0)
                    }
                }
            }
        }
        val bytes = performBytes(request("POST", path, requestBody), longClient)
        return parse(bytes) as? JsonObject ?: throw ApiError.InvalidResponse
    }

    private suspend fun perform(method: String, path: String, body: RequestBody?, long: Boolean = false): ByteArray =
        performBytes(request(method, path, body), if (long) longClient else client)

    private suspend fun performBytes(req: Request, using: OkHttpClient): ByteArray {
        // The body is read inside OkHttp's background callback: Android forbids socket reads on the main thread.
        val (code, data) = using.newCall(req).awaitBytes()
        check(code, data)
        return data
    }

    /** Opens an SSE endpoint and emits the payload of every `data:` line (lines end at LF only). */
    fun events(path: String): Flow<String> = flow {
        val call = streamClient.newCall(request("GET", path, null, "text/event-stream"))
        val response = try {
            call.execute()
        } catch (e: IOException) {
            throw map(e)
        }
        response.use { r ->
            check(r.code, if (r.isSuccessful) null else r.body?.bytes())
            val source = r.body?.source() ?: throw ApiError.InvalidResponse
            try {
                while (true) {
                    // okio splits lines at "\n" only (U+2028 inside JSON never cuts an event).
                    val line = source.readUtf8Line() ?: break
                    Sse.payload(line)?.let { emit(it) }
                }
            } catch (e: IOException) {
                throw map(e)
            } finally {
                call.cancel()
            }
        }
    }.flowOn(Dispatchers.IO)

    /** Cancels everything this client has in flight (signing out). */
    fun invalidate() {
        client.dispatcher.cancelAll()
        streamClient.dispatcher.cancelAll()
        longClient.dispatcher.cancelAll()
    }

    companion object {
        fun parse(data: ByteArray): JsonElement {
            if (data.isEmpty()) return JsonObject(emptyMap())
            return J.parse(String(data, Charsets.UTF_8)) ?: throw ApiError.InvalidResponse
        }

        fun check(status: Int, data: ByteArray?) {
            if (status in 200..299) return
            if (status == 401) throw ApiError.Unauthorized
            val message = data?.let { J.obj(String(it, Charsets.UTF_8))?.str("error") }.orEmpty()
            throw ApiError.Server(status, message)
        }

        fun map(e: Throwable): Throwable = when (e) {
            is ApiError -> e
            is kotlinx.coroutines.CancellationException -> e
            is SSLException -> ApiError.Insecure
            is IOException -> if (e.message?.contains("Canceled", true) == true) kotlinx.coroutines.CancellationException("cancelled") else ApiError.Unreachable
            else -> ApiError.Unreachable
        }
    }
}

/** Runs the call and reads the whole answer on OkHttp's own thread; returns the status and the body. */
private suspend fun Call.awaitBytes(): Pair<Int, ByteArray> = suspendCancellableCoroutine { cont ->
    enqueue(object : Callback {
        override fun onFailure(call: Call, e: IOException) {
            if (!cont.isCancelled) cont.resumeWithException(ApiClient.map(e))
        }

        override fun onResponse(call: Call, response: Response) {
            val result = try {
                response.use { r -> r.code to (r.body?.bytes() ?: ByteArray(0)) }
            } catch (e: IOException) {
                if (!cont.isCancelled) cont.resumeWithException(ApiClient.map(e))
                return
            }
            cont.resume(result)
        }
    })
    cont.invokeOnCancellation {
        try {
            cancel()
        } catch (_: Throwable) {
        }
    }
}
