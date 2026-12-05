import { collectTypes, loadOperations, signatureOf } from "./catalog";
import { AUTH_URL, GQL_URL, SNAPSHOT } from "./paths";

export function schemaSdl(): string {
  const ops = loadOperations();
  const queries = ops.filter((op) => op.kind === "query");
  const mutations = ops.filter((op) => op.kind === "mutation");
  const lines = [
    `# Reconstructed from crew-cli on ${SNAPSHOT}.`,
    "# Not Crew's schema. Introspection is disabled. This file will be wrong in places.",
    "# Root fields are the ones in docs/api-operations.md. Payload type names are omitted",
    "# unless this repository describes the fields it sends.",
    "",
    "scalar Date",
    "scalar Unknown",
    "",
  ];
  const types = collectTypes().filter((type) => type.kind === "input" && type.fields.length);
  for (const type of types) {
    lines.push(`input ${type.name} {`);
    for (const field of type.fields) {
      const gqlType = field.type && field.type !== "object" ? field.type : "Unknown";
      lines.push(`  ${field.name}: ${gqlType}`);
    }
    lines.push("}", "");
  }
  const root = (kind: "Query" | "Mutation", list: typeof ops) => {
    lines.push(`type ${kind} {`);
    const seen = new Set<string>();
    for (const op of list) {
      for (const name of op.roots) {
        if (seen.has(name)) continue;
        seen.add(name);
        const args = op.args.map((arg) => `${arg.name}: ${arg.type || "Unknown"}`).join(", ");
        lines.push(`  ${name}${args ? `(${args})` : ""}: Unknown`);
      }
    }
    lines.push("}", "");
  };
  root("Query", queries);
  root("Mutation", mutations);
  lines.push("# Operation documents this CLI can name:");
  for (const op of ops.filter((op) => op.desc.signature || op.cli)) {
    lines.push(`# ${op.name}`);
    lines.push(...(op.desc.signature || signatureOf(op)).split("\n").map((line) => `# ${line}`));
  }
  return lines.join("\n") + "\n";
}

export function openApi(): string {
  return `openapi: 3.1.0
info:
  title: Crew individual auth (unofficial reconstruction)
  version: "${SNAPSHOT}"
  description: |
    Reconstructed from crew-cli. Not Crew's OpenAPI document.
    Phone numbers in examples are fictional.
servers:
  - url: ${AUTH_URL}
paths:
  /send_sms_otp:
    post:
      operationId: send_sms_otp
      requestBody:
        required: true
        content:
          application/json:
            schema:
              type: object
              required: [phone]
              properties:
                phone:
                  type: string
                  description: US or Canada number, 10 digits.
                  examples: ["5551234567"]
      responses:
        "200":
          description: JSON body with phone_id. Example data only.
  /auth_sms_otp:
    post:
      operationId: auth_sms_otp
      requestBody:
        required: true
        content:
          application/json:
            schema:
              type: object
              required: [otp, phone_id]
              properties:
                otp:
                  type: string
                phone_id:
                  type: string
      responses:
        "200":
          description: |
            Token in the authorization response header.
            Body includes email (often masked) and isSingleFactor.
  /send_email_otp:
    post:
      operationId: send_email_otp
      parameters:
        - in: header
          name: Authorization
          required: true
          schema:
            type: string
      requestBody:
        required: true
        content:
          application/json:
            schema:
              type: object
              required: [email]
              properties:
                email:
                  type: string
                  examples: ["you@example.com"]
      responses:
        "200":
          description: JSON body with email_id, and a rotated token header.
  /auth_email_otp:
    post:
      operationId: auth_email_otp
      parameters:
        - in: header
          name: Authorization
          required: true
          schema:
            type: string
      requestBody:
        required: true
        content:
          application/json:
            schema:
              type: object
              required: [otp, email_id]
              properties:
                otp:
                  type: string
                email_id:
                  type: string
      responses:
        "200":
          description: Session token in the authorization response header.
`;
}

export function errorsJson(): string {
  return JSON.stringify(
    [
      { saw: "HTTP 401", means: "Token rejected.", retry: "maybe", evidence: "tested" },
      { saw: "errors[] on HTTP 200", means: "Document or input rejected.", retry: "yes-after-fix", evidence: "tested" },
      { saw: "HTTP 500 on bad pagination", means: "Page arguments were not accepted.", retry: "yes-after-fix", evidence: "tested" },
      { saw: "introspection forbidden", means: "Introspection is off.", retry: "no", evidence: "tested" },
      { saw: "HTTP 429", means: "Not seen. Would be a rate limit.", retry: "maybe", evidence: "unknown" },
      { saw: "timeout or other 5xx on a write", means: "Outcome unknown.", retry: "no", evidence: "unknown" },
    ],
    null,
    2,
  );
}

export function postmanCollection(): string {
  const item = (name: string, url: string, body: unknown, auth = false) => ({
    name,
    request: {
      method: "POST",
      header: [
        { key: "Content-Type", value: "application/json" },
        ...(auth ? [{ key: "Authorization", value: "Bearer {{CREW_TOKEN}}" }] : []),
      ],
      url,
      body: { mode: "raw", raw: JSON.stringify(body, null, 2) },
    },
  });
  return JSON.stringify(
    {
      info: {
        name: "Crew API (unofficial)",
        description: `Reconstructed ${SNAPSHOT}. Token variable is CREW_TOKEN. Example data is fictional. GraphQL is ${GQL_URL}.`,
        schema: "https://schema.getpostman.com/json/collection/v2.1.0/collection.json",
      },
      variable: [{ key: "CREW_TOKEN", value: "" }],
      item: [
        item("send_sms_otp", `${AUTH_URL}/send_sms_otp`, { phone: "5551234567" }),
        item("auth_sms_otp", `${AUTH_URL}/auth_sms_otp`, { otp: "123456", phone_id: "example-phone-id" }),
        item("send_email_otp", `${AUTH_URL}/send_email_otp`, { email: "you@example.com" }, true),
        item("auth_email_otp", `${AUTH_URL}/auth_email_otp`, { otp: "654321", email_id: "example-email-id" }, true),
        item("currentUser", GQL_URL, { query: "query CurrentUser { currentUser { id } }" }, true),
      ],
    },
    null,
    2,
  );
}
