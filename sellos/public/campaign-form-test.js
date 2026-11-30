/* The campaign form test page (SOS-P4-12). It takes the embed snippet the campaign forms screen made from the
 * address fragment (never sent to the server), asks for the key when the snippet holds the placeholder, and
 * puts the div and the script into the page the way a website would. */
(function () {
	"use strict";
	var PLACEHOLDER = "PASTE_YOUR_LEAD_INTAKE_KEY";
	var snippet = decodeURIComponent(window.location.hash.slice(1));
	var host = document.getElementById("host");
	var doc = new DOMParser().parseFromString(snippet, "text/html");
	var div = doc.querySelector(".sellos-campaign-form");
	var tag = doc.querySelector("script[src]");

	function load(key) {
		host.textContent = "";
		var box = document.createElement("div");
		Array.prototype.forEach.call(div.attributes, function (a) {
			box.setAttribute(a.name, a.value);
		});
		host.appendChild(box);
		var script = document.createElement("script");
		script.src = tag.getAttribute("src");
		script.setAttribute("data-sellos-key", key);
		host.appendChild(script);
	}

	if (!div || !tag) {
		host.textContent = "Open this page from the campaign forms screen.";
		return;
	}
	var key = tag.getAttribute("data-sellos-key") || "";
	if (key && key !== PLACEHOLDER) {
		load(key);
		return;
	}
	document.getElementById("key-row").hidden = false;
	document.getElementById("key-use").addEventListener("click", function () {
		var value = document.getElementById("key").value.trim();
		if (value) load(value);
	});
})();
