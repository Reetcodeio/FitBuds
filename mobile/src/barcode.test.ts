// Run: node --test src/barcode.test.ts
import { test } from "node:test";
import assert from "node:assert/strict";
import { digitsLookWrong, isRetail, lookupIssue, retailDigits } from "./barcode.ts";

const CODE = "8901764061103";
// The API's own words, from api/packages.py and api/db.py.
const NOT_LISTED = ["Product missing from the catalog. Enter the printed label.", "No cached label. Enter the package label."];
const PROVIDER_DOWN = "Could not reach the product catalog. Retry or enter the label.";

test("retail codes are 8, 12, 13 or 14 digits, with spaces and dashes ignored", () => {
  assert.equal(retailDigits("8 901764-061103"), CODE);
  for (const ok of ["12345670", "012345678905", CODE, "08901764061103"]) assert.ok(isRetail(ok), ok);
  for (const bad of ["", "123", "123456789", "89017640611O3", "890176406110345"]) assert.ok(!isRetail(bad), bad);
});

test("a mistyped digit is noticed, and eight digit codes are left alone", () => {
  assert.equal(digitsLookWrong(CODE), false);
  assert.equal(digitsLookWrong("012345678905"), false);
  assert.equal(digitsLookWrong("8901764061104"), true);
  assert.equal(digitsLookWrong("12345678"), false);
});

test("only the API's own not-listed answer means an unknown product", () => {
  for (const message of NOT_LISTED) {
    const issue = lookupIssue(404, message, false, CODE);
    assert.equal(issue.kind, "unknown");
    assert.equal(issue.next, "label");
  }
  // A proxy's or another server's 404 says nothing about the product.
  assert.equal(lookupIssue(404, "Not Found").kind, "service");
  assert.equal(lookupIssue(404, "That didn’t work. Check the details and try again.").kind, "service");
});

test("an unknown code with a wrong check digit asks for the digits first", () => {
  const issue = lookupIssue(404, NOT_LISTED[0], false, "8901764061104");
  assert.equal(issue.next, "edit");
  assert.match(issue.text, /one digit looks wrong/);
});

test("the product catalogue being down is not a FitBuds failure", () => {
  assert.equal(lookupIssue(503, PROVIDER_DOWN).kind, "catalog");
  assert.equal(lookupIssue(503, "Sign-in service unavailable.").kind, "service");
  assert.equal(lookupIssue(500, "The service had a problem. Try again in a moment.").kind, "service");
});

test("no failure that skipped the check reads as not found, and each can be retried", () => {
  const unchecked = [
    lookupIssue(500, "x"), lookupIssue(502, "x"), lookupIssue(503, PROVIDER_DOWN), lookupIssue(0, "x"),
    lookupIssue(0, "x", true), lookupIssue(429, "Try again in a minute."), lookupIssue(401, "Sign in to continue."),
  ];
  for (const issue of unchecked) {
    assert.notEqual(issue.kind, "unknown");
    assert.equal(issue.next, "retry");
    assert.doesNotMatch(issue.title + issue.text, /not found|no product/i);
  }
  assert.deepEqual(unchecked.map((v) => v.kind), ["service", "service", "catalog", "offline", "slow", "limit", "signin"]);
});

test("a listed product without usable values keeps the server's reason and offers the label", () => {
  const reason = "The catalog has no energy value for this drink. Enter the package label.";
  const issue = lookupIssue(422, reason);
  assert.deepEqual([issue.kind, issue.text, issue.next], ["incomplete", reason, "label"]);
  assert.equal(lookupIssue(422, "Enter an 8, 12, 13 or 14 digit barcode.").kind, "digits");
});
