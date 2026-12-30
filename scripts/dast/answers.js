// ZAP runs this for every answer it gets, also in the attack phase, which its own counters and passive rules skip.
// Counts the answers by status (dast.code.201 and so on, read by plan.yaml), and turns each server error into an
// alert that names the request. ZAP has no rule for that, and odd input that ends in one is a fault of ours.
const Alert = Java.type("org.parosproxy.paros.core.scanner.Alert");
const HistoryReference = Java.type("org.parosproxy.paros.model.HistoryReference");
const SessionStructure = Java.type("org.zaproxy.zap.model.SessionStructure");
const Stats = Java.type("org.zaproxy.zap.utils.Stats");
const alerts = control.getExtensionLoader().getExtension("ExtensionAlert");

function sendingRequest(msg, initiator, helper) {}

function responseReceived(msg, initiator, helper) {
  const code = msg.getResponseHeader().getStatusCode();
  const uri = msg.getRequestHeader().getURI();
  Stats.incCounter(SessionStructure.getHostName(uri), "dast.code." + code);
  if (code < 500) return;
  const alert = new Alert(100000, 1, 3, "Server error");
  alert.setMessage(msg);
  alert.setUri(uri.toString());
  alert.setParam("status " + code);
  alert.setAttack(msg.getRequestBody().toString().slice(0, 300));
  alerts.alertFound(alert, new HistoryReference(model.getSession(), HistoryReference.TYPE_ZAP_USER, msg));
}
