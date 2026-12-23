/**
 * Shekel Budget App -- Signing In, Re-confirming and Adding With a Passkey
 *
 * A passkey signs in on its own (step#2538), and re-confirms a signed-in
 * account before a sensitive change (/reauth, beside the password and code,
 * ruling#3541).  For either, this module asks the server for the
 * ceremony's options, has the device sign them when the person unlocks it
 * with Face ID, a fingerprint or its passcode, and posts the device's answer
 * in the page's passkey form, which the server checks and answers with a
 * redirect, as the password form is answered.  The two forms differ only in
 * what FORMS below says of them.
 *
 * Two ways in, on the sign-in page:
 *
 *   - the email box's autofill: where the browser offers it (conditional
 *     mediation), a ceremony waits for the person to choose a passkey from
 *     the box's suggestions (the box carries autocomplete="username
 *     webauthn");
 *   - the "Sign in with a passkey" button, which stops that ceremony and
 *     shows the device's own sheet.
 *
 * The re-confirm page has the button alone ("Re-confirm with your passkey"),
 * and its options name the account's own passkeys, so the device offers no
 * one else's: the server begins no re-confirm for an account holding none.
 *
 * Both use ONE set of options, fetched before either is needed: the server
 * keeps one ceremony per session, and Safari shows the passkey sheet only
 * when it is asked inside the person's tap, so the button cannot wait for a
 * fetch first.  The button is disabled while the options are fetched and
 * while its own ceremony is being answered, and nothing fetches new options
 * then: they would replace, on the server, the ceremony the person is
 * answering.  Each ceremony is given only what is left of its challenge's
 * life, so the device gives up before the server would refuse its answer.
 *
 * A challenge lives five minutes and a waiting autofill ceremony never gives
 * up of its own accord, so the sign-in page fetches the options again once
 * their timeout has passed (or on return to a page that was hidden then).
 * The page's form token lives an hour, so once a refresh is refused for it
 * (a 400, which only the form token's check answers there) the page reloads,
 * which brings a new token and new options.  So a sign-in page left open
 * still signs in at the first try, but in two cases.  A passkey that signed
 * in on another device since these options were fetched is refused, once,
 * because the challenge is older than its last use; the retry has new
 * options.  And a refresh stops the email box's ceremony even while the
 * person is answering it, since the browser does not say that someone is, so
 * they choose the passkey again.
 *
 * The re-confirm page never fetches on a timer: it is signed in, so each
 * request it sent would be the session's activity, and a page left open and
 * unattended would never reach the twelve-hour idle sign-out
 * (ruling#3474).  It fetches when the page opens, on return to a page that was
 * hidden once the options in hand have lapsed (or none are held), and at a
 * tap that finds them lapsed, which says so and fetches, so the next tap has
 * them.  An options request the server
 * redirected (to the sign-in page, once the session has ended) reloads the
 * page, which then shows that page.
 *
 * Adding a passkey (the Security page's "Add a Passkey", behind the
 * re-confirm) asks the device twice, each at a tap of its own: to make the
 * passkey, and then to sign in with it, and only a passkey that so signs is
 * kept (ruling#3525).  Its form, data-passkey-add, is never submitted by
 * the browser: the add's options are fetched when the page opens, the new
 * passkey and its name are posted to data-registration-url, whose answer is
 * the sign-in's options, and the sign-in is posted to the form's action,
 * whose answer is where the page goes next.  The second ask has its own tap
 * because the first spent the person's gesture and a request lies between
 * them.  A refusal says the server's sentence; one that leaves the add in
 * flight (another passkey chose) asks again, and any other begins a new add.
 *
 * A passkey the device made and Shekel did not keep stays in the password
 * manager, so an add that ends without keeping it says to delete it there
 * (ADD_MESSAGES.notKept), unless an account may be keeping it; the second
 * step says it too, for an add that is left.  That holds for a step the
 * server redirected before its route ran (the re-confirm lapsed, or the
 * session ended) as for one it refused, and the sentence stays until the next
 * tap: the new add's request, begun behind it, neither reloads the page nor
 * says anything over it.  One whose keeping went unanswered may have been
 * kept, so the page says where to look, and to delete the passkey only if it
 * is not there.
 *
 * WebAuthn wants bytes where its JSON carries unpadded base64url text, both
 * ways.  This module converts them itself rather than through
 * PublicKeyCredential.parseRequestOptionsFromJSON() and toJSON(), which not
 * every browser or passkey manager has.
 *
 * No inline script (CSP): the page says everything by data-* attributes on
 * its passkey form, data-passkey-sign-in or data-passkey-re-confirm:
 *
 *   <form data-passkey-sign-in data-options-url="...">
 *     <input name="csrf_token">       also sent with the options' request
 *     <input name="credential">       where the device's answer is written
 *     <button data-action="passkey-sign-in">   ("passkey-re-confirm")
 *     <div data-passkey-message hidden>   where a plain message is shown
 *
 * or data-passkey-add:
 *
 *   <form data-passkey-add action="..." data-options-url="..."
 *         data-registration-url="..." data-added-on="Dec 23, 2026">
 *     <input name="csrf_token">, <input name="credential">, as above
 *     <input name="name">                the passkey's name
 *     <div data-passkey-add-make>        the first step, holding
 *       <button data-action="passkey-add">
 *     <div data-passkey-add-sign-in hidden>   the second, holding
 *       <button data-action="passkey-add-sign-in">
 *     <div data-passkey-message hidden>
 */

(function () {
  "use strict";

  /** The status the add's requests answer a refusal with. */
  var REFUSED = 422;

  /** What the add form tells the person, in plain words, where it cannot go on. */
  var ADD_MESSAGES = {
    unsupported: "This browser cannot make a passkey. " +
      "Your password still signs you in.",
    alreadyHere: "This device already holds one of your passkeys for " +
      "Shekel. Your Security page lists it.",
    makeCancelled: "Making the passkey did not finish. You can try again.",
    signInCancelled: "Signing in with the new passkey did not finish. " +
      "You can try again.",
    notReady: "This page was not ready to make a passkey. Please try again.",
    makeFailed: "Your device could not make the passkey just then. " +
      "Please try again.",
    signInFailed: "Your device could not sign in with the passkey just then. " +
      "Please try again.",
    addFailed: "Shekel could not add the passkey just then. Please try again.",
    stopped: "Adding the passkey did not finish. Please try again: Shekel may " +
      "first ask you to confirm it is you.",
    lapsed: "That took too long. Please make the passkey again.",
    notKept: "Shekel did not keep the passkey you just made: delete it from " +
      "your password manager.",
    unknown: "This page could not tell whether Shekel kept the passkey. " +
      "Your Security page shows whether it was added: if it is not listed " +
      "there, delete it from your password manager."
  };

  /**
   * The two passkey forms, and what each does that the other does not.
   *
   *   attribute  the form's own data-* attribute;
   *   action     its button's data-action;
   *   autofill   whether a ceremony waits on the email box's autofill (the
   *              sign-in page's alone has the box);
   *   timed      whether the options are fetched again on a timer: never on
   *              a signed-in page, where a request is the session's activity;
   *   messages   what the person is told, in plain words, when it cannot go
   *              on.
   */
  var FORMS = [
    {
      attribute: "data-passkey-sign-in",
      action: "passkey-sign-in",
      autofill: true,
      timed: true,
      messages: {
        unsupported: "This browser cannot use a passkey. " +
          "Please sign in with your email and password.",
        cancelled: "The passkey sign-in did not finish. " +
          "You can try again, or sign in with your email and password.",
        failed: "The passkey sign-in could not start. " +
          "Please try again, or sign in with your email and password."
      }
    },
    {
      attribute: "data-passkey-re-confirm",
      action: "passkey-re-confirm",
      autofill: false,
      timed: false,
      messages: {
        unsupported: "This browser cannot use a passkey. " +
          "Please re-enter your password instead.",
        cancelled: "Re-confirming with your passkey did not finish. " +
          "You can try again, or re-enter your password.",
        failed: "Your passkey could not be asked just then. " +
          "Please try again, or re-enter your password."
      }
    }
  ];

  /**
   * Return the bytes unpadded base64url *text* holds.
   *
   * @param {string} text  Base64url text, as WebAuthn's JSON writes binary.
   * @returns {ArrayBuffer} Its bytes.
   */
  function toBytes(text) {
    var base64 = text.replace(/-/g, "+").replace(/_/g, "/");
    while (base64.length % 4 !== 0) {
      base64 += "=";
    }
    var binary = window.atob(base64);
    var bytes = new Uint8Array(binary.length);
    for (let i = 0; i < binary.length; i++) {
      bytes[i] = binary.charCodeAt(i);
    }
    return bytes.buffer;
  }

  /**
   * Return *buffer* as unpadded base64url text.
   *
   * @param {ArrayBuffer} buffer  Bytes the device returned.
   * @returns {string} Their base64url text, which the server reads.
   */
  function toText(buffer) {
    var bytes = new Uint8Array(buffer);
    var binary = "";
    for (let i = 0; i < bytes.length; i++) {
      binary += String.fromCharCode(bytes[i]);
    }
    return window.btoa(binary)
      .replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
  }

  /**
   * Return the options navigator.credentials.get() takes, from the server's JSON.
   *
   * @param {Object} json  The server's options: {publicKey: {...}}.
   * @returns {Object} The publicKey options, their binary members as bytes.
   */
  function requestOptions(json) {
    var publicKey = Object.assign({}, json.publicKey);
    publicKey.challenge = toBytes(publicKey.challenge);
    if (publicKey.allowCredentials) {
      publicKey.allowCredentials = descriptors(publicKey.allowCredentials);
    }
    return publicKey;
  }

  /**
   * Return the options navigator.credentials.create() takes, from the server's JSON.
   *
   * The new passkey is named to the device by *label* and the account's email,
   * for display alone: every passkey of an account would otherwise read alike
   * in a password manager, and the server reads neither name back.
   *
   * @param {Object} json  The server's options: {publicKey: {...}}.
   * @param {string} label  The passkey's name and the day it is added.
   * @returns {Object} The publicKey options, their binary members as bytes.
   */
  function creationOptions(json, label) {
    var publicKey = Object.assign({}, json.publicKey);
    publicKey.challenge = toBytes(publicKey.challenge);
    // The account's email comes last, so a row cut short loses its end.  A
    // manager shows one of the two names, so both say the same.
    var shown = label + " - " + publicKey.user.name;
    publicKey.user = {
      id: toBytes(publicKey.user.id),
      name: shown,
      displayName: shown
    };
    if (publicKey.excludeCredentials) {
      publicKey.excludeCredentials = descriptors(publicKey.excludeCredentials);
    }
    return publicKey;
  }

  /**
   * Return passkey descriptors with their ids as bytes.
   *
   * @param {Array<Object>} list  Descriptors as the server's JSON writes them.
   * @returns {Array<Object>} The same descriptors, each id as bytes.
   */
  function descriptors(list) {
    return list.map(function (descriptor) {
      return Object.assign({}, descriptor, { id: toBytes(descriptor.id) });
    });
  }

  /**
   * Return the device's answer as the JSON the server reads.
   *
   * Both ids are written from rawId, so they are the same text whatever the
   * browser put in id.  Shekel asks for no extension, so none is reported.
   *
   * @param {PublicKeyCredential} credential  What navigator.credentials.get()
   *   resolved to.
   * @returns {string} The answer's JSON.
   */
  function answerJSON(credential) {
    var response = credential.response;
    var id = toText(credential.rawId);
    var answer = {
      id: id,
      rawId: id,
      type: credential.type,
      response: {
        clientDataJSON: toText(response.clientDataJSON),
        authenticatorData: toText(response.authenticatorData),
        signature: toText(response.signature)
      },
      clientExtensionResults: {}
    };
    if (response.userHandle) {
      answer.response.userHandle = toText(response.userHandle);
    }
    return JSON.stringify(answer);
  }

  /**
   * Return the new passkey navigator.credentials.create() made, as the JSON the server reads.
   *
   * @param {PublicKeyCredential} credential  What create() resolved to.
   * @returns {string} The registration's JSON.
   */
  function registrationJSON(credential) {
    var id = toText(credential.rawId);
    return JSON.stringify({
      id: id,
      rawId: id,
      type: credential.type,
      response: {
        clientDataJSON: toText(credential.response.clientDataJSON),
        attestationObject: toText(credential.response.attestationObject)
      },
      clientExtensionResults: {}
    });
  }

  /**
   * POST to *url* for JSON: a ceremony's options, or the add's next step.
   *
   * A request the server redirected wants the page reloaded, which then
   * shows where the server sent it: the sign-in page once a signed-in page's
   * session has ended, or the re-confirm once the add's has lapsed.  A 400 is
   * the form token's check, so once *renewable* (options have arrived on
   * this page, so its token was good) it is the token lapsing, and a reload
   * brings a new one.  Either way the route never ran, and the promise is
   * rejected with an error whose reload is true, for the caller to reload once
   * the person has nothing left to read.
   *
   * @param {string} url  Where to post.
   * @param {string} token  The page's form token.
   * @param {FormData|undefined} body  The form's controls, or none.
   * @param {boolean} renewable  Whether a 400 is the token lapsing.
   * @returns {Promise<Object>} {answer} for a success's JSON, or {refusal}
   *   for the add's refusal (REFUSED): its message, and its retry and forget.
   */
  function post(url, token, body, renewable) {
    return fetch(url, {
      method: "POST",
      headers: { "X-CSRFToken": token, "Accept": "application/json" },
      body: body,
      credentials: "same-origin"
    }).then(function (response) {
      if (response.redirected || (response.status === 400 && renewable)) {
        const reload = new Error("passkey request wants the page reloaded");
        reload.reload = true;
        throw reload;
      }
      if (response.status === REFUSED) {
        return response.json().then(function (refusal) {
          return { refusal: refusal };
        });
      }
      if (!response.ok) {
        throw new Error("passkey request answered " + response.status);
      }
      return response.json().then(function (answer) {
        return { answer: answer };
      });
    });
  }

  /**
   * Return whether this browser can use a passkey at all.
   *
   * @returns {boolean} True where WebAuthn's credentials API is present.
   */
  function supported() {
    return typeof window.PublicKeyCredential === "function" &&
      Boolean(navigator.credentials) &&
      typeof navigator.credentials.get === "function";
  }

  /**
   * Wire one passkey form: its options, any waiting ceremony and its button.
   *
   * @param {HTMLFormElement} form  The form carrying kind.attribute.
   * @param {Object} kind  Its entry in FORMS.
   */
  function init(form, kind) {
    var button = form.querySelector('[data-action="' + kind.action + '"]');
    var message = form.querySelector("[data-passkey-message]");
    var field = form.elements.namedItem("credential");
    var token = form.elements.namedItem("csrf_token").value;

    // The options in hand: {options, asked}, asked being when they were
    // requested, so their age is never under-counted.  null while none are.
    var ready = null;
    // The fetch of options in flight, so two callers share one.
    var fetching = null;
    // Whether options have ever arrived on this page: a refusal after that
    // is the page's form token lapsing, never a page that could not start.
    var arrived = false;
    // The waiting autofill ceremony's AbortController, or null.
    var waiting = null;
    // Whether the button's own ceremony is being answered.
    var asking = false;
    // Whether the browser offers passkeys from the email box's autofill.
    var autofill = false;
    // Set once an answer is posted: nothing begins after it.
    var submitted = false;

    function say(text) {
      message.textContent = text;
      message.hidden = false;
    }

    function age() {
      return Date.now() - ready.asked;
    }

    function stale() {
      return age() >= ready.options.publicKey.timeout;
    }

    function publicKeyNow() {
      // What is left of the challenge's life, so the device gives up before
      // the server would refuse its answer.
      var publicKey = requestOptions(ready.options);
      publicKey.timeout = Math.max(0, ready.options.publicKey.timeout - age());
      return publicKey;
    }

    function stopWaiting() {
      if (waiting !== null) {
        waiting.abort();
        waiting = null;
      }
    }

    function submit(credential) {
      submitted = true;
      stopWaiting();
      button.disabled = true;
      field.value = answerJSON(credential);
      form.submit();
    }

    function wait() {
      var controller = new AbortController();
      waiting = controller;
      navigator.credentials.get({
        publicKey: publicKeyNow(),
        mediation: "conditional",
        signal: controller.signal
      }).then(function (credential) {
        if (waiting === controller && credential) {
          submit(credential);
        }
      }, function () {
        // Stopped by this module, or refused: the person never asked for
        // this ceremony, so it says nothing, and the button still works.
        if (waiting === controller) {
          waiting = null;
        }
      });
    }

    function refresh() {
      // Never while the button's ceremony is answered: new options would
      // replace it on the server.  A fetch that failed is tried again too.
      if (submitted || asking || document.hidden) {
        return;
      }
      if (ready === null ? fetching === null : stale()) {
        prepare();
      }
    }

    function prepare() {
      if (fetching !== null || asking || submitted) {
        return;
      }
      stopWaiting();
      ready = null;
      button.disabled = true;
      var asked = Date.now();
      // Once options have arrived, a 400 is the form token lapsing, and the
      // sign-in form would be refused for it too.
      fetching = post(form.dataset.optionsUrl, token, undefined, arrived)
        .then(function (result) {
          if (!result.answer) {
            throw new Error("passkey options were refused");
          }
          return result.answer;
        })
        .then(function (options) {
          fetching = null;
          if (submitted) {
            return;
          }
          arrived = true;
          ready = { options: options, asked: asked };
          button.disabled = false;
          if (kind.timed) {
            window.setTimeout(refresh, options.publicKey.timeout);
          }
          if (autofill) {
            wait();
          }
        }, function (error) {
          if (error && error.reload) {
            window.location.reload();
            return;
          }
          // The button is left on: a tap says so and asks again.
          fetching = null;
          button.disabled = false;
        });
    }

    button.addEventListener("click", function () {
      message.hidden = true;
      if (!supported()) {
        say(kind.messages.unsupported);
        return;
      }
      if (asking) {
        return;
      }
      if (ready === null || stale()) {
        say(kind.messages.failed);
        prepare();
        return;
      }
      stopWaiting();
      asking = true;
      button.disabled = true;
      // Asked here, inside the tap, with nothing awaited first: Safari shows
      // the passkey sheet only in answer to the person's own gesture.
      navigator.credentials.get({ publicKey: publicKeyNow() })
        .then(function (credential) {
          if (!credential) {
            throw new Error("no passkey was chosen");
          }
          asking = false;
          submit(credential);
        })
        .catch(function (error) {
          asking = false;
          button.disabled = false;
          say(error && error.name === "NotAllowedError"
            ? kind.messages.cancelled : kind.messages.failed);
          // The same options serve the next try while they live: the
          // server's ceremony was never answered.
          if (stale()) {
            prepare();
          } else if (autofill) {
            wait();
          }
        });
    });

    if (!supported()) {
      return;
    }
    document.addEventListener("visibilitychange", refresh);
    if (!kind.autofill) {
      prepare();
      return;
    }
    var offered = typeof PublicKeyCredential.isConditionalMediationAvailable === "function"
      ? PublicKeyCredential.isConditionalMediationAvailable()
      : Promise.resolve(false);
    offered.then(function (available) {
      autofill = available === true;
    }, function () {
      autofill = false;
    }).then(prepare);
  }

  /**
   * Wire the add form: its options, then its two steps, each at its own tap.
   *
   * @param {HTMLFormElement} form  The form carrying data-passkey-add.
   */
  function initAdd(form) {
    var makeButton = form.querySelector('[data-action="passkey-add"]');
    var signInButton = form.querySelector('[data-action="passkey-add-sign-in"]');
    var makeStep = form.querySelector("[data-passkey-add-make]");
    var signInStep = form.querySelector("[data-passkey-add-sign-in]");
    var message = form.querySelector("[data-passkey-message]");
    var name = form.elements.namedItem("name");
    var field = form.elements.namedItem("credential");
    var token = form.elements.namedItem("csrf_token").value;

    // The add's options in hand, {options, asked}, asked being when they
    // were requested, so their age is never under-counted; null while none
    // are.  An add's options are answered once: the next add needs its own.
    var ready = null;
    // The fetch of options in flight, so two callers share one.
    var fetching = null;
    // Whether options have ever arrived on this page (post's renewable).
    var arrived = false;
    // The new passkey's sign-in's options, {options, asked}, once the server
    // checked it, until the add keeps it or ends; null otherwise.
    var signIn = null;
    // Whether the device is being asked, or a step's answer posted.
    var asking = false;
    // Whether the message on screen says what became of a passkey the device
    // made: only the person's next tap takes it away, never an answer to a
    // request of the page's own.
    var ended = false;
    // Set once the passkey is kept, or its keeping's outcome is unknown:
    // nothing begins after it.
    var finished = false;

    function say(text) {
      message.textContent = text;
      message.hidden = false;
    }

    function lapsed(held) {
      return Date.now() - held.asked >= held.options.publicKey.timeout;
    }

    function remaining(held) {
      // What is left of the challenge's life, so the device gives up before
      // the server would refuse its answer.
      return Math.max(0, held.options.publicKey.timeout - (Date.now() - held.asked));
    }

    function showSignIn(shown) {
      makeStep.hidden = shown;
      signInStep.hidden = !shown;
      signInButton.disabled = !shown;
      // The name went with the new passkey: it is the one that is kept.
      name.readOnly = shown;
    }

    function prepare() {
      if (fetching !== null || asking || finished || signIn !== null) {
        return;
      }
      ready = null;
      makeButton.disabled = true;
      var asked = Date.now();
      fetching = post(form.dataset.optionsUrl, token, undefined, arrived)
        .then(function (result) {
          fetching = null;
          makeButton.disabled = false;
          if (result.refusal) {
            // An account holding the most passkeys it may, in the server's
            // words; while ended, the next tap asks again and says it.
            if (!ended) {
              say(result.refusal.message);
            }
            return;
          }
          arrived = true;
          ready = { options: result.answer, asked: asked };
        }, function (error) {
          if (error && error.reload && !ended) {
            window.location.reload();
            return;
          }
          // The button is left on: a tap says so and asks again, and reloads
          // then if that is what the server wants.
          fetching = null;
          makeButton.disabled = false;
        });
    }

    function startOver(text, forget) {
      // The add has ended after the device made its passkey: forget is
      // whether no account keeps it, so that it is right to delete it.
      ended = true;
      signIn = null;
      showSignIn(false);
      say(forget ? text + " " + ADD_MESSAGES.notKept : text);
      prepare();
    }

    function register(credential) {
      field.value = registrationJSON(credential);
      var body = new FormData(form);
      field.value = "";
      var asked = Date.now();
      post(form.dataset.registrationUrl, token, body, true).then(function (result) {
        asking = false;
        if (result.refusal) {
          startOver(result.refusal.message, result.refusal.forget);
          return;
        }
        signIn = { options: result.answer, asked: asked };
        showSignIn(true);
      }, function (error) {
        asking = false;
        // Whatever the server did, nothing is kept until the sign-in, and
        // the new add replaces this one.
        startOver(
          error && error.reload ? ADD_MESSAGES.stopped : ADD_MESSAGES.addFailed,
          true
        );
      });
    }

    function keep(credential) {
      field.value = answerJSON(credential);
      var body = new FormData(form);
      field.value = "";
      post(form.action, token, body, true).then(function (result) {
        asking = false;
        if (result.answer) {
          finished = true;
          window.location.assign(result.answer.location);
          return;
        }
        if (result.refusal.retry) {
          // The add is still in flight: the same options ask again.
          signInButton.disabled = false;
          say(result.refusal.message);
          return;
        }
        startOver(result.refusal.message, result.refusal.forget);
      }, function (error) {
        asking = false;
        if (error && error.reload) {
          // The route never ran: nothing was kept.
          startOver(ADD_MESSAGES.stopped, true);
          return;
        }
        // The server may have kept the passkey, so the second step goes: its
        // text says to delete it.
        finished = true;
        signInStep.hidden = true;
        say(ADD_MESSAGES.unknown);
      });
    }

    function madeNothing(error) {
      // Why create() made nothing, in the person's words.  InvalidStateError
      // is the device holding a passkey the options excluded, one of the
      // account's own, which a retry cannot get past.
      if (error && error.name === "InvalidStateError") {
        return ADD_MESSAGES.alreadyHere;
      }
      return error && error.name === "NotAllowedError"
        ? ADD_MESSAGES.makeCancelled : ADD_MESSAGES.makeFailed;
    }

    // The form is never the browser's to submit: Enter in the name does not
    // post an empty answer.
    form.addEventListener("submit", function (event) {
      event.preventDefault();
    });

    makeButton.addEventListener("click", function () {
      message.hidden = true;
      ended = false;
      if (!supported()) {
        say(ADD_MESSAGES.unsupported);
        return;
      }
      if (asking || finished) {
        return;
      }
      if (!name.checkValidity()) {
        name.reportValidity();
        return;
      }
      if (ready === null || lapsed(ready)) {
        say(ADD_MESSAGES.notReady);
        prepare();
        return;
      }
      var held = ready;
      var publicKey = creationOptions(
        held.options, name.value.trim() + ", " + form.dataset.addedOn
      );
      publicKey.timeout = remaining(held);
      asking = true;
      makeButton.disabled = true;
      // Asked here, inside the tap, with nothing awaited first: Safari shows
      // the passkey sheet only in answer to the person's own gesture.
      navigator.credentials.create({ publicKey: publicKey })
        .then(function (credential) {
          if (!credential) {
            throw new Error("no passkey was made");
          }
          return credential;
        })
        .then(function (credential) {
          ready = null;
          register(credential);
        }, function (error) {
          asking = false;
          makeButton.disabled = false;
          say(madeNothing(error));
          // The server's add was never answered, so the same options serve
          // the next try while they live.
          if (lapsed(held)) {
            prepare();
          }
        });
    });

    signInButton.addEventListener("click", function () {
      message.hidden = true;
      if (asking || finished || signIn === null) {
        return;
      }
      if (lapsed(signIn)) {
        // Never kept: a keeping that kept it ends the page.
        startOver(ADD_MESSAGES.lapsed, true);
        return;
      }
      var publicKey = requestOptions(signIn.options);
      publicKey.timeout = remaining(signIn);
      asking = true;
      signInButton.disabled = true;
      // Its own tap, for the same reason as the first.
      navigator.credentials.get({ publicKey: publicKey })
        .then(function (credential) {
          if (!credential) {
            throw new Error("no passkey was chosen");
          }
          return credential;
        })
        .then(keep, function (error) {
          asking = false;
          signInButton.disabled = false;
          say(error && error.name === "NotAllowedError"
            ? ADD_MESSAGES.signInCancelled : ADD_MESSAGES.signInFailed);
        });
    });

    if (!supported() || typeof navigator.credentials.create !== "function") {
      say(ADD_MESSAGES.unsupported);
      makeButton.disabled = true;
      return;
    }
    // A signed-in page fetches on no timer (a request is the session's
    // activity): on return to a page hidden while its options lapsed, and
    // at a tap that finds them lapsed.
    document.addEventListener("visibilitychange", function () {
      if (!document.hidden && (ready === null ? fetching === null : lapsed(ready))) {
        prepare();
      }
    });
    prepare();
  }

  function initAll() {
    FORMS.forEach(function (kind) {
      var forms = document.querySelectorAll("form[" + kind.attribute + "]");
      for (let i = 0; i < forms.length; i++) {
        init(forms[i], kind);
      }
    });
    var adds = document.querySelectorAll("form[data-passkey-add]");
    for (let i = 0; i < adds.length; i++) {
      initAdd(adds[i]);
    }
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", initAll);
  } else {
    initAll();
  }
})();
