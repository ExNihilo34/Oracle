package com.exnihilo34.oracle.ui

import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.imePadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.safeDrawingPadding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.text.KeyboardActions
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.QrCodeScanner
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.Icon
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.OutlinedTextFieldDefaults
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.LocalFocusManager
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.text.input.KeyboardCapitalization
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.exnihilo34.oracle.OracleApp
import com.exnihilo34.oracle.core.ApiError
import com.exnihilo34.oracle.core.ServerAddress
import com.exnihilo34.oracle.ui.theme.O
import com.google.mlkit.vision.barcode.common.Barcode
import com.google.mlkit.vision.codescanner.GmsBarcodeScannerOptions
import com.google.mlkit.vision.codescanner.GmsBarcodeScanning
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.launch

@Composable
fun oracleFieldColors() = OutlinedTextFieldDefaults.colors(
    focusedBorderColor = O.accent,
    unfocusedBorderColor = O.borderStrong,
    focusedContainerColor = O.surface,
    unfocusedContainerColor = O.surface,
    cursorColor = O.accent,
    focusedTextColor = O.text,
    unfocusedTextColor = O.text,
    focusedPlaceholderColor = O.textTertiary,
    unfocusedPlaceholderColor = O.textTertiary,
    focusedLabelColor = O.accent,
    unfocusedLabelColor = O.textTertiary,
)

/** Pairing: the PC's address and the code shown in Oracle → Settings → Connect iPhone, or its QR code. */
@Composable
fun ConnectScreen(app: OracleApp) {
    val session = app.session
    val notice by session.connectNotice.collectAsState()
    var address by rememberSaveable { mutableStateOf(session.serverAddress) }
    var code by rememberSaveable { mutableStateOf("") }
    var error by remember { mutableStateOf<String?>(null) }
    var busy by remember { mutableStateOf(false) }
    val scope = rememberCoroutineScope()
    val focus = LocalFocusManager.current
    val context = LocalContext.current
    val canConnect = !busy && address.isNotBlank() && ServerAddress.formatCode(code).length == 9

    fun connect() {
        if (!canConnect) return
        focus.clearFocus()
        busy = true
        error = null
        scope.launch {
            try {
                session.pair(address, code)
            } catch (e: CancellationException) {
                throw e
            } catch (e: Throwable) {
                error = pairingMessage(e)
            } finally {
                busy = false
            }
        }
    }

    fun scan() {
        val options = GmsBarcodeScannerOptions.Builder().setBarcodeFormats(Barcode.FORMAT_QR_CODE).enableAutoZoom().build()
        GmsBarcodeScanning.getClient(context, options).startScan()
            .addOnSuccessListener { barcode ->
                val parsed = ServerAddress.parsePairing(barcode.rawValue.orEmpty())
                if (parsed.server == null && parsed.code == null) {
                    error = "That QR code isn't from Oracle. On your PC, open Oracle → Settings → Connect iPhone and scan the code there."
                    return@addOnSuccessListener
                }
                parsed.server?.let { address = ServerAddress.normalize(it) ?: it }
                parsed.code?.let { code = it }
                error = null
                connect()
            }
            .addOnFailureListener {
                error = "The QR scanner couldn't start. Type the address and code instead."
            }
    }

    val handed by app.pairing.collectAsState()
    LaunchedEffect(handed) {
        val payload = handed ?: return@LaunchedEffect
        app.pairing.value = null
        val parsed = ServerAddress.parsePairing(payload)
        parsed.server?.let { address = ServerAddress.normalize(it) ?: it }
        parsed.code?.let { code = it }
    }

    Box(Modifier.fillMaxSize().background(O.bg)) {
        GlyphRain()
        Column(
            Modifier
                .fillMaxSize()
                .safeDrawingPadding()
                .imePadding()
                .verticalScroll(rememberScrollState())
                .padding(horizontal = 24.dp, vertical = 32.dp),
            horizontalAlignment = Alignment.CenterHorizontally,
            verticalArrangement = Arrangement.Center,
        ) {
            Column(Modifier.widthIn(max = 420.dp).fillMaxWidth(), horizontalAlignment = Alignment.CenterHorizontally) {
                LogoMark(56.dp)
                Spacer(Modifier.height(20.dp))
                Text("Connect to Oracle", style = O.largeTitle, textAlign = TextAlign.Center)
                Spacer(Modifier.height(8.dp))
                Text(
                    "Enter your PC's address and the pairing code shown in Oracle, or scan the QR code.",
                    style = O.sub, textAlign = TextAlign.Center,
                )
                notice?.let {
                    Spacer(Modifier.height(16.dp))
                    Text(it, style = O.sub, color = O.warning, textAlign = TextAlign.Center)
                }
                Spacer(Modifier.height(28.dp))
                OutlinedTextField(
                    value = address,
                    onValueChange = { address = it; error = null },
                    label = { Text("Server address") },
                    placeholder = { Text("https://my-pc.tailnet.ts.net") },
                    singleLine = true,
                    keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Uri, imeAction = ImeAction.Next, autoCorrectEnabled = false),
                    colors = oracleFieldColors(),
                    shape = O.r12,
                    modifier = Modifier.fillMaxWidth(),
                )
                Spacer(Modifier.height(12.dp))
                OutlinedTextField(
                    value = code,
                    onValueChange = { code = ServerAddress.formatCode(it); error = null },
                    label = { Text("Pairing code") },
                    placeholder = { Text("ABCD-EFGH") },
                    singleLine = true,
                    textStyle = TextStyle(fontFamily = O.mono, fontSize = 18.sp, letterSpacing = 2.sp, color = O.text),
                    keyboardOptions = KeyboardOptions(capitalization = KeyboardCapitalization.Characters, autoCorrectEnabled = false, keyboardType = KeyboardType.Ascii, imeAction = ImeAction.Go),
                    keyboardActions = KeyboardActions(onGo = { connect() }),
                    colors = oracleFieldColors(),
                    shape = O.r12,
                    modifier = Modifier.fillMaxWidth(),
                )
                error?.let {
                    Spacer(Modifier.height(12.dp))
                    Text(it, style = O.sub, color = O.danger, modifier = Modifier.fillMaxWidth())
                }
                Spacer(Modifier.height(20.dp))
                Box(contentAlignment = Alignment.Center, modifier = Modifier.fillMaxWidth()) {
                    PrimaryButton(if (busy) "" else "Connect", Modifier.fillMaxWidth(), enabled = canConnect) { connect() }
                    if (busy) CircularProgressIndicator(Modifier.size(20.dp), color = O.onAccent, strokeWidth = 2.dp)
                }
                Spacer(Modifier.height(8.dp))
                TextButton(onClick = { scan() }, modifier = Modifier.fillMaxWidth().height(48.dp)) {
                    Icon(Icons.Outlined.QrCodeScanner, null, tint = O.accent, modifier = Modifier.size(20.dp))
                    Spacer(Modifier.size(8.dp))
                    Text("Scan QR code", color = O.accent, style = O.callout)
                }
                Spacer(Modifier.height(20.dp))
                Text(
                    "Don't have a code? On your PC, open Oracle → Settings → Connect iPhone (it works for Android phones too). The phone needs the Tailscale app, signed in to the same account as your PC.",
                    style = O.foot, textAlign = TextAlign.Center,
                )
            }
        }
    }
}

fun pairingMessage(e: Throwable): String {
    val api = e as? ApiError ?: return ApiError.Unreachable.message.orEmpty()
    return when {
        api is ApiError.Server && (api.status == 400 || api.status == 404 || api.status == 410) ->
            "That code didn't work or expired. Make a new one in Oracle → Settings → Connect iPhone."
        api is ApiError.Server && api.status == 429 -> "Too many tries. Wait a few minutes, then try again."
        api is ApiError.Unauthorized -> "That code didn't work or expired. Make a new one in Oracle → Settings → Connect iPhone."
        api is ApiError.InvalidResponse -> "That address answered, but it isn't Oracle. Check the address in Oracle → Settings → Connect iPhone."
        else -> api.message.orEmpty()
    }
}
