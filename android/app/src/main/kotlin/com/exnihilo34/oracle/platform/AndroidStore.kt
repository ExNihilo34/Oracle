package com.exnihilo34.oracle.platform

import android.content.Context
import android.security.keystore.KeyGenParameterSpec
import android.security.keystore.KeyProperties
import android.util.Base64
import com.exnihilo34.oracle.core.Store
import java.security.KeyStore
import javax.crypto.Cipher
import javax.crypto.KeyGenerator
import javax.crypto.SecretKey
import javax.crypto.spec.GCMParameterSpec

/**
 * Where the pairing is kept. The device token is encrypted with a key that never leaves the
 * phone's Android Keystore (AES-GCM), so a copy of the app's files can't be used to reach the PC.
 */
class AndroidStore(context: Context) : Store {
    private val prefs = context.getSharedPreferences("oracle", Context.MODE_PRIVATE)

    override var server: String
        get() = prefs.getString("server", "").orEmpty()
        set(value) = prefs.edit().putString("server", value).apply()

    override var deviceName: String
        get() = prefs.getString("deviceName", "").orEmpty()
        set(value) = prefs.edit().putString("deviceName", value).apply()

    override var userName: String
        get() = prefs.getString("userName", "").orEmpty()
        set(value) = prefs.edit().putString("userName", value).apply()

    override var token: String?
        get() = prefs.getString("token", null)?.let { decrypt(it) }
        set(value) {
            if (value.isNullOrEmpty()) prefs.edit().remove("token").apply()
            else prefs.edit().putString("token", encrypt(value)).apply()
        }

    private fun key(): SecretKey {
        val store = KeyStore.getInstance("AndroidKeyStore").apply { load(null) }
        (store.getEntry(ALIAS, null) as? KeyStore.SecretKeyEntry)?.let { return it.secretKey }
        val generator = KeyGenerator.getInstance(KeyProperties.KEY_ALGORITHM_AES, "AndroidKeyStore")
        generator.init(
            KeyGenParameterSpec.Builder(ALIAS, KeyProperties.PURPOSE_ENCRYPT or KeyProperties.PURPOSE_DECRYPT)
                .setBlockModes(KeyProperties.BLOCK_MODE_GCM)
                .setEncryptionPaddings(KeyProperties.ENCRYPTION_PADDING_NONE)
                .setKeySize(256)
                .build(),
        )
        return generator.generateKey()
    }

    private fun encrypt(text: String): String {
        val cipher = Cipher.getInstance("AES/GCM/NoPadding")
        cipher.init(Cipher.ENCRYPT_MODE, key())
        val sealed = cipher.iv + cipher.doFinal(text.toByteArray())
        return Base64.encodeToString(sealed, Base64.NO_WRAP)
    }

    private fun decrypt(stored: String): String? = try {
        val bytes = Base64.decode(stored, Base64.NO_WRAP)
        val cipher = Cipher.getInstance("AES/GCM/NoPadding")
        cipher.init(Cipher.DECRYPT_MODE, key(), GCMParameterSpec(128, bytes, 0, 12))
        String(cipher.doFinal(bytes, 12, bytes.size - 12))
    } catch (_: Exception) {
        // The key is gone (the phone was restored): pair again.
        null
    }

    // Settings of this app (not the PC's).
    var updateMode: String
        get() = prefs.getString("updateMode", "auto") ?: "auto"
        set(value) = prefs.edit().putString("updateMode", value).apply()

    var updateEtag: String
        get() = prefs.getString("updateEtag", "").orEmpty()
        set(value) = prefs.edit().putString("updateEtag", value).apply()

    var updateCache: String
        get() = prefs.getString("updateCache", "").orEmpty()
        set(value) = prefs.edit().putString("updateCache", value).apply()

    var skippedVersion: String
        get() = prefs.getString("skippedVersion", "").orEmpty()
        set(value) = prefs.edit().putString("skippedVersion", value).apply()

    var lastCheck: Long
        get() = prefs.getLong("lastCheck", 0)
        set(value) = prefs.edit().putLong("lastCheck", value).apply()

    var updatedFrom: String
        get() = prefs.getString("updatedFrom", "").orEmpty()
        set(value) = prefs.edit().putString("updatedFrom", value).apply()

    companion object {
        private const val ALIAS = "oracle-token"
    }
}
