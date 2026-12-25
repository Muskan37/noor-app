/* Noor — encrypted chat vault (runs only in the user's browser).

   Goal: conversations are kept on the user's own device, but nobody can
   read them without the user's PIN or pattern — not us (the server never
   receives them), not someone who picks up the device, and not someone who
   copies the browser's storage.

   How it works (Web Crypto API, no third-party code):

   1. Set-up. The user picks a 6-digit PIN or a pattern.
        salt (16 random bytes)
        KEK  = PBKDF2-SHA256(secret, salt, 600 000 rounds) -> AES-256-GCM key
        an RSA-OAEP-3072 key pair is generated
        private key -> encrypted with KEK (AES-GCM)      -> stored
        public key  -> stored as-is (it can only LOCK, never unlock)

   2. Saving a chat (no PIN needed, so chatting is never interrupted).
        each conversation gets its own random AES-256-GCM key
        messages are encrypted with that key (fresh IV on every save)
        the conversation key is wrapped with the PUBLIC key -> stored

   3. Reading old chats (PIN/pattern needed).
        KEK re-derived -> private key decrypted -> conversation keys
        unwrapped -> messages decrypted. A wrong PIN fails the AES-GCM
        authentication check, so there is no "is this right?" hint stored.

   Nothing readable is ever written to storage: not the messages, not the
   PIN, not a hash of the PIN, not titles. Only ciphertext + timestamps.

   Honest limits (also shown to users in Settings):
   - A forgotten PIN/pattern cannot be recovered; the chats are gone.
   - Someone who copies the storage can try guesses offline. 600 000 PBKDF2
     rounds make each guess slow, and a 6-digit PIN / longer pattern helps,
     but a short secret is still the weakest link.
   - The message being answered right now is sent to the server and the
     AI provider to generate the reply (not stored by Noor).
*/
(function (root) {
  "use strict";

  var VAULT_KEY = "noor.vault";          // vault metadata (salt, keys)
  var CHATS_KEY = "noor.vault.chats";    // encrypted conversations
  var FAILS_KEY = "noor.vault.fails";    // wrong-attempt counter (soft lockout)
  var LEGACY_CHATS_KEY = "noor.chats";   // old PLAINTEXT history (migrated + deleted)
  var ITERATIONS = 600000;
  var MAX_CHATS = 50;

  var subtle = root.crypto && root.crypto.subtle;
  var enc = new TextEncoder();
  var dec = new TextDecoder();

  // ---------- storage (injectable for tests) ----------
  var store = {
    get: function (k) { try { return root.localStorage.getItem(k); } catch (e) { return null; } },
    set: function (k, v) { root.localStorage.setItem(k, v); },
    del: function (k) { try { root.localStorage.removeItem(k); } catch (e) {} },
  };

  // ---------- helpers ----------
  function b64(buf) {
    var bytes = new Uint8Array(buf), s = "";
    for (var i = 0; i < bytes.length; i += 0x8000) {
      s += String.fromCharCode.apply(null, bytes.subarray(i, i + 0x8000));
    }
    return root.btoa(s);
  }
  function unb64(str) {
    var s = root.atob(str), out = new Uint8Array(s.length);
    for (var i = 0; i < s.length; i++) out[i] = s.charCodeAt(i);
    return out;
  }
  function rand(n) { var a = new Uint8Array(n); root.crypto.getRandomValues(a); return a; }
  function readJSON(k, fallback) {
    try { var v = store.get(k); return v ? JSON.parse(v) : fallback; } catch (e) { return fallback; }
  }
  function newId() { return b64(rand(12)).replace(/[^a-zA-Z0-9]/g, "").slice(0, 16); }

  function normaliseSecret(kind, secret) {
    if (kind === "pin") {
      if (!/^\d{6}$/.test(secret)) throw new Error("PIN must be exactly 6 digits");
    } else if (kind === "pattern") {
      var dots = String(secret).split("-");
      if (dots.length < 4) throw new Error("Pattern must connect at least 4 dots");
    } else {
      throw new Error("Unknown lock type");
    }
    return kind + ":" + secret;      // a PIN and a pattern never collide
  }

  async function deriveKEK(kind, secret, salt, iterations) {
    var base = await subtle.importKey("raw", enc.encode(normaliseSecret(kind, secret)),
                                      "PBKDF2", false, ["deriveKey"]);
    return subtle.deriveKey(
      { name: "PBKDF2", hash: "SHA-256", salt: salt, iterations: iterations },
      base, { name: "AES-GCM", length: 256 }, false, ["encrypt", "decrypt"]);
  }

  async function importPublic(vault) {
    return subtle.importKey("spki", unb64(vault.pub),
                            { name: "RSA-OAEP", hash: "SHA-256" }, false, ["wrapKey"]);
  }

  // ---------- public API ----------
  var Vault = {
    isSupported: function () { return !!(subtle && root.TextEncoder && root.localStorage !== undefined); },
    exists: function () { return !!readJSON(VAULT_KEY, null); },
    kind: function () { var v = readJSON(VAULT_KEY, null); return v ? v.kind : null; },
    count: function () { return readJSON(CHATS_KEY, []).length; },
    hasLegacyPlaintext: function () { return !!store.get(LEGACY_CHATS_KEY); },

    /** Create the vault. Moves any old plaintext chats in, then deletes them. */
    setup: async function (kind, secret) {
      var salt = rand(16);
      var kek = await deriveKEK(kind, secret, salt, ITERATIONS);
      var pair = await subtle.generateKey(
        { name: "RSA-OAEP", modulusLength: 3072, publicExponent: new Uint8Array([1, 0, 1]), hash: "SHA-256" },
        true, ["wrapKey", "unwrapKey"]);
      var pkcs8 = await subtle.exportKey("pkcs8", pair.privateKey);
      var spki = await subtle.exportKey("spki", pair.publicKey);
      var iv = rand(12);
      var encPriv = await subtle.encrypt({ name: "AES-GCM", iv: iv }, kek, pkcs8);
      var vault = { v: 1, kind: kind, iter: ITERATIONS, salt: b64(salt),
                    pub: b64(spki), priv: b64(encPriv), privIv: b64(iv),
                    created: new Date().toISOString() };
      store.set(VAULT_KEY, JSON.stringify(vault));
      store.set(CHATS_KEY, JSON.stringify([]));
      store.del(FAILS_KEY);

      // Migrate the old unencrypted history, then remove it for good.
      var legacy = readJSON(LEGACY_CHATS_KEY, null);
      if (Array.isArray(legacy) && legacy.length) {
        var conv = await Vault.startConversation();
        await Vault.save(conv, legacy);
      }
      store.del(LEGACY_CHATS_KEY);
      return true;
    },

    /** Begin a new conversation: fresh AES key, wrapped with the public key. */
    startConversation: async function () {
      var vault = readJSON(VAULT_KEY, null);
      if (!vault) return null;
      var key = await subtle.generateKey({ name: "AES-GCM", length: 256 }, true, ["encrypt", "decrypt"]);
      var wrapped = await subtle.wrapKey("raw", key, await importPublic(vault), { name: "RSA-OAEP" });
      return { id: newId(), key: key, wk: b64(wrapped), created: new Date().toISOString() };
    },

    /** Encrypt and store the whole conversation (overwrites the same id). */
    save: async function (conv, messages) {
      if (!conv || !Array.isArray(messages) || !messages.length) return;
      var iv = rand(12);
      var ct = await subtle.encrypt({ name: "AES-GCM", iv: iv }, conv.key,
                                    enc.encode(JSON.stringify({ messages: messages })));
      var list = readJSON(CHATS_KEY, []).filter(function (c) { return c.id !== conv.id; });
      list.push({ id: conv.id, created: conv.created, updated: new Date().toISOString(),
                  wk: conv.wk, iv: b64(iv), ct: b64(ct) });
      if (list.length > MAX_CHATS) list = list.slice(-MAX_CHATS);
      store.set(CHATS_KEY, JSON.stringify(list));
    },

    /** Soft lockout after repeated wrong tries (slows casual guessing). */
    lockoutRemainingMs: function () {
      var f = readJSON(FAILS_KEY, { n: 0, until: 0 });
      return Math.max(0, (f.until || 0) - Date.now());
    },

    /** Unlock with PIN/pattern. Returns a session object or throws. */
    unlock: async function (secret) {
      var vault = readJSON(VAULT_KEY, null);
      if (!vault) throw new Error("no-vault");
      if (Vault.lockoutRemainingMs() > 0) throw new Error("locked-out");
      var kek = await deriveKEK(vault.kind, secret, unb64(vault.salt), vault.iter);
      var privateKey;
      try {
        var pkcs8 = await subtle.decrypt({ name: "AES-GCM", iv: unb64(vault.privIv) }, kek, unb64(vault.priv));
        privateKey = await subtle.importKey("pkcs8", pkcs8, { name: "RSA-OAEP", hash: "SHA-256" },
                                            false, ["unwrapKey"]);
      } catch (e) {
        var f = readJSON(FAILS_KEY, { n: 0, until: 0 });
        f.n = (f.n || 0) + 1;
        if (f.n >= 5) f.until = Date.now() + Math.min(30000 * Math.pow(2, f.n - 5), 30 * 60000);
        store.set(FAILS_KEY, JSON.stringify(f));
        throw new Error("wrong-secret");
      }
      store.del(FAILS_KEY);
      return { privateKey: privateKey, kek: kek, vault: vault };
    },

    /** Decrypt all stored conversations with an unlocked session. */
    readAll: async function (session) {
      var out = [];
      var list = readJSON(CHATS_KEY, []);
      for (var i = 0; i < list.length; i++) {
        var c = list[i];
        try {
          var key = await subtle.unwrapKey("raw", unb64(c.wk), session.privateKey, { name: "RSA-OAEP" },
                                           { name: "AES-GCM", length: 256 }, true, ["encrypt", "decrypt"]);
          var pt = await subtle.decrypt({ name: "AES-GCM", iv: unb64(c.iv) }, key, unb64(c.ct));
          var data = JSON.parse(dec.decode(pt));
          out.push({ id: c.id, created: c.created, updated: c.updated, messages: data.messages || [],
                     conv: { id: c.id, key: key, wk: c.wk, created: c.created } });
        } catch (e) { /* skip a damaged record rather than failing everything */ }
      }
      return out.reverse();   // newest first
    },

    /** Delete every saved conversation but keep the lock itself. */
    deleteAllChats: function () {
      if (readJSON(VAULT_KEY, null)) store.set(CHATS_KEY, JSON.stringify([]));
      store.del(LEGACY_CHATS_KEY);
    },

    deleteConversation: function (id) {
      store.set(CHATS_KEY, JSON.stringify(readJSON(CHATS_KEY, []).filter(function (c) { return c.id !== id; })));
    },

    /** Change PIN/pattern: re-encrypt the private key only (chats untouched). */
    changeSecret: async function (session, newKind, newSecret) {
      var pkcs8 = await subtle.exportKey("pkcs8", await Vault._exportablePrivate(session));
      var salt = rand(16);
      var kek = await deriveKEK(newKind, newSecret, salt, ITERATIONS);
      var iv = rand(12);
      var encPriv = await subtle.encrypt({ name: "AES-GCM", iv: iv }, kek, pkcs8);
      var v = session.vault;
      v.kind = newKind; v.salt = b64(salt); v.iter = ITERATIONS; v.priv = b64(encPriv); v.privIv = b64(iv);
      store.set(VAULT_KEY, JSON.stringify(v));
    },
    _exportablePrivate: async function (session) {
      var v = session.vault;
      var raw = await subtle.decrypt({ name: "AES-GCM", iv: unb64(v.privIv) }, session.kek, unb64(v.priv));
      return subtle.importKey("pkcs8", raw, { name: "RSA-OAEP", hash: "SHA-256" }, true, ["unwrapKey"]);
    },

    /** Forgot the PIN? The only way out is to erase the vault and its chats. */
    reset: function () {
      store.del(VAULT_KEY); store.del(CHATS_KEY); store.del(FAILS_KEY); store.del(LEGACY_CHATS_KEY);
    },

    _setStore: function (s) { store = s; },   // tests only
    _keys: { VAULT_KEY: VAULT_KEY, CHATS_KEY: CHATS_KEY, LEGACY_CHATS_KEY: LEGACY_CHATS_KEY },
  };

  root.NoorVault = Vault;
})(typeof window !== "undefined" ? window : globalThis);
