import test from "node:test";
import assert from "node:assert/strict";

import { buildAttemptBody, buildLocationBody, currentPosition, isOnRoute, normalizePin } from
  "../../frontend/web/delivery/evidence.js";

const position = { coords: { latitude: 19.4326, longitude: -99.1332, accuracy: 12.6 } };

test("successful attempt carries location and PIN, never trusts pinVerified", () => {
  const body = buildAttemptBody({ successful: true, recipientName: "Juan", deliveryPin: " 0427 ",
    position });
  assert.equal(body.latitude, 19.4326);
  assert.equal(body.longitude, -99.1332);
  assert.equal(body.deliveryPin, "0427");
  assert.equal(body.pinVerified, false);
  assert.equal(body.failureReason, null);
});

test("without permission or signal the attempt degrades to null coordinates", () => {
  const body = buildAttemptBody({ successful: true, recipientName: "Juan", position: null });
  assert.equal(body.latitude, null);
  assert.equal(body.longitude, null);
  assert.equal(body.deliveryPin, null);
});

test("failed attempt sends the reason and no PIN", () => {
  const body = buildAttemptBody({ successful: false, failureReason: "CUSTOMER_NOT_HOME",
    deliveryPin: "1234", position });
  assert.equal(body.failureReason, "CUSTOMER_NOT_HOME");
  assert.equal(body.deliveryPin, null);
  assert.equal(body.recipientName, null);
});

test("PIN must be exactly four digits", () => {
  assert.equal(normalizePin("12a4"), null);
  assert.equal(normalizePin("12345"), null);
  assert.equal(normalizePin("0007"), "0007");
});

test("location body rounds accuracy and skips empty fixes", () => {
  assert.deepEqual(buildLocationBody(position),
    { latitude: 19.4326, longitude: -99.1332, accuracyMeters: 13 });
  assert.equal(buildLocationBody(null), null);
});

test("tracking only while some job is on route", () => {
  assert.equal(isOnRoute([{ status: "ASSIGNED" }]), false);
  assert.equal(isOnRoute([{ status: "ASSIGNED" }, { status: "IN_TRANSIT" }]), true);
});

test("currentPosition resolves null on denial or missing API", async () => {
  assert.equal(await currentPosition(undefined), null);
  const denied = { getCurrentPosition: (_ok, fail) => fail(new Error("denied")) };
  assert.equal(await currentPosition(denied), null);
  const ok = { getCurrentPosition: (done) => done(position) };
  assert.equal(await currentPosition(ok), position);
});
