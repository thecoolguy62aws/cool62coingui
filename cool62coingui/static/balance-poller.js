// SPDX-FileCopyrightText: © 2026 thecoolguy62aws
// SPDX-License-Identifier: AGPL-3.0-or-later

(function () {
    "use strict";

    function createBalancePoller(options) {
        const opts = options || {};
        const intervalMs = Number(opts.intervalMs) > 0 ? Number(opts.intervalMs) : 15000;
        const onBalances = typeof opts.onBalances === "function" ? opts.onBalances : function () {};

        const addresses = [];
        const seen = new Set();
        (opts.addresses || []).forEach(function (address) {
            if (typeof address !== "string" || address === "" || seen.has(address)) return;
            seen.add(address);
            addresses.push(address);
        });

        let timer = null;
        let inFlight = false;
        let stopped = false;

        function errorMap() {
            const map = {};
            addresses.forEach(function (address) {
                map[address] = "Error";
            });
            return map;
        }

        async function refresh() {
            if (stopped || inFlight || addresses.length === 0) return;
            inFlight = true;
            try {
                const result = await window.pywebview.api.balances(addresses);
                if (stopped) return;
                if (result && typeof result === "object") {
                    onBalances(result);
                } else {
                    onBalances(errorMap());
                }
            } catch (err) {
                if (stopped) return;
                console.error("Failed to refresh balances:", err);
                onBalances(errorMap());
            } finally {
                inFlight = false;
            }
        }

        function start() {
            if (timer !== null || addresses.length === 0) return;
            stopped = false;
            refresh();
            timer = setInterval(refresh, intervalMs);
        }

        function stop() {
            stopped = true;
            if (timer !== null) {
                clearInterval(timer);
                timer = null;
            }
        }

        return {
            addresses: addresses,
            refresh: refresh,
            start: start,
            stop: stop
        };
    }

    window.createBalancePoller = createBalancePoller;
})();
