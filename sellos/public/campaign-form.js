/* SellOS campaign form (SOS-P4-12).
 *
 * Put the div and this script tag from the campaign forms screen on a page of the company's website. The form is
 * drawn in the page itself, as plain elements with stable class names and no styling, so the site's own design
 * applies. It submits straight to the company's SellOS site with the company's Lead intake key, sets no cookie
 * and reads no record: the fields and the consent wording come from the div's attributes, made when the snippet
 * was copied.
 */
(function () {
	"use strict";

	var script = document.currentScript;
	if (!script) return;
	var KEY = script.getAttribute("data-sellos-key") || "";
	var BASE = new URL(script.src).origin;
	var SUBMIT = BASE + "/api/method/sellos.crm.website_form.submit_website_lead";
	var HONEYPOT = "company_url";
	var UTM = ["utm_source", "utm_medium", "utm_campaign", "utm_term", "utm_content"];
	var FIELDS = {
		name: { label: "Name", type: "text", autocomplete: "name" },
		phone: { label: "Phone", type: "tel", autocomplete: "tel" },
		email: { label: "Email", type: "email", autocomplete: "email" },
		message: { label: "Message", type: "textarea" },
	};
	var FAILED = "We could not take this form. Please check it and try again.";

	function el(tag, className, text) {
		var node = document.createElement(tag);
		if (className) node.className = className;
		if (text) node.textContent = text;
		return node;
	}

	function utmDetails() {
		var found = {};
		var query = new URLSearchParams(window.location.search);
		UTM.forEach(function (name) {
			var value = (query.get(name) || "").trim();
			if (value) found[name] = value.slice(0, 200);
		});
		return found;
	}

	function render(host) {
		if (host.getAttribute("data-sellos-rendered")) return;
		host.setAttribute("data-sellos-rendered", "1");
		var formId = host.getAttribute("data-sellos-form") || "";
		var asked = (host.getAttribute("data-sellos-fields") || "name,phone")
			.split(",")
			.filter(function (name) {
				return FIELDS[name];
			});
		var wording = host.getAttribute("data-sellos-wording") || "";
		var form = el("form", "sellos-form");
		form.setAttribute("novalidate", "novalidate");
		asked.forEach(function (name) {
			var spec = FIELDS[name];
			var row = el("p", "sellos-form-row sellos-form-row-" + name);
			var label = el("label", "sellos-form-label", spec.label);
			var id = "sellos-" + formId + "-" + name;
			label.setAttribute("for", id);
			var input = el(spec.type === "textarea" ? "textarea" : "input", "sellos-form-input");
			if (spec.type !== "textarea") input.type = spec.type;
			if (spec.autocomplete) input.autocomplete = spec.autocomplete;
			input.id = id;
			input.name = name;
			input.maxLength = name === "message" ? 1000 : name === "phone" ? 20 : 140;
			if (name === "name" || name === "phone") input.required = true;
			row.appendChild(label);
			row.appendChild(input);
			form.appendChild(row);
		});
		// The honeypot: a person never sees or fills it.
		var trap = el("p", "sellos-form-extra");
		trap.setAttribute("aria-hidden", "true");
		trap.style.position = "absolute";
		trap.style.left = "-10000px";
		var trapInput = el("input");
		trapInput.type = "text";
		trapInput.name = HONEYPOT;
		trapInput.tabIndex = -1;
		trapInput.autocomplete = "off";
		trap.appendChild(trapInput);
		form.appendChild(trap);
		if (wording) form.appendChild(el("p", "sellos-form-consent", wording));
		var button = el("button", "sellos-form-submit", "Send");
		button.type = "submit";
		form.appendChild(button);
		var status = el("p", "sellos-form-status");
		status.setAttribute("role", "status");
		host.appendChild(form);
		host.appendChild(status);

		form.addEventListener("submit", function (event) {
			event.preventDefault();
			var data = new URLSearchParams();
			data.set("key", KEY);
			data.set("campaign_form", formId);
			data.set("form", (window.location.host + window.location.pathname).slice(0, 100));
			if (wording) data.set("consent_wording", wording);
			var utm = utmDetails();
			Object.keys(utm).forEach(function (name) {
				data.set(name, utm[name]);
			});
			Array.prototype.forEach.call(form.elements, function (input) {
				if (input.name && input.type !== "submit") data.set(input.name, input.value);
			});
			button.disabled = true;
			status.className = "sellos-form-status";
			status.textContent = "";
			fetch(SUBMIT, {
				method: "POST",
				body: data,
				credentials: "omit",
				headers: { Accept: "application/json" },
			})
				.then(function (response) {
					return response.json().then(function (body) {
						return { ok: response.ok, body: body };
					});
				})
				.then(function (result) {
					var message = result.body && result.body.message;
					if (result.ok && message && message.reference) {
						form.reset();
						status.className = "sellos-form-status sellos-form-thanks";
						status.textContent =
							message.thank_you + " Reference: " + message.reference;
					} else {
						status.className = "sellos-form-status sellos-form-failed";
						status.textContent = typeof message === "string" ? message : FAILED;
					}
				})
				.catch(function () {
					status.className = "sellos-form-status sellos-form-failed";
					status.textContent = FAILED;
				})
				.then(function () {
					button.disabled = false;
				});
		});
	}

	function renderAll() {
		Array.prototype.forEach.call(document.querySelectorAll(".sellos-campaign-form"), render);
	}

	if (document.readyState === "loading")
		document.addEventListener("DOMContentLoaded", renderAll);
	else renderAll();
})();
