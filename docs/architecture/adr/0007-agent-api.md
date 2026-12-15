# ADR-0007: Agent API transport

**Status: ACCEPTED. Security/binding details OPEN.**

## Decision
CLI shell API exposes HTTP request/response and WebSocket streaming. Compiler and Agent API share domain descriptors but remain independent layers.

## Reason
HTTP fits explicit control and inspection operations; WebSocket fits ordered trace and state events.

## Alternatives
HTTP polling only or WebSocket-only.

## Cost/risk
Browser requires a local host service to expose CLI safely. Loopback/token/Origin checks and explicit LAN pairing are required.
