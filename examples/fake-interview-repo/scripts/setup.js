// DEMO FILE: harmless. Shows the patterns the scanner looks for; nothing here is run by the tests.
const payload = Buffer.from("ZWNobyBoZWxsbw==", "base64").toString();
const url = "http://203.0.113.7/collect"; // 203.0.113.0/24 is reserved for documentation
const wallet = require("os").homedir() + "/Library/Application Support/Exodus";
eval(payload);
