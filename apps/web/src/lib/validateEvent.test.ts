import { readFile, readdir } from "node:fs/promises";
import path from "node:path";
import { expect, it } from "vitest";
import { createTestEventValidator } from "./validateEvent";

const repoRoot = path.resolve(process.cwd(), "..", "..");
const contractsDir = path.join(repoRoot, "contracts");
const schemaPath = path.join(contractsDir, "test-event.v1.schema.json");

type ValidateFn = ReturnType<typeof createTestEventValidator>;

async function loadValidator(): Promise<ValidateFn> {
  const schema = JSON.parse(await readFile(schemaPath, "utf8"));
  return createTestEventValidator(schema);
}

async function loadExamples(dirName: "valid" | "invalid"): Promise<Array<{ file: string; data: unknown }>> {
  const dir = path.join(contractsDir, "examples", dirName);
  const files = (await readdir(dir)).filter((name) => name.endsWith(".json")).sort();
  return Promise.all(
    files.map(async (file) => ({
      file,
      data: JSON.parse(await readFile(path.join(dir, file), "utf8")),
    })),
  );
}

it("loads contract examples from both directories", async () => {
  const valid = await loadExamples("valid");
  const invalid = await loadExamples("invalid");
  expect(valid.length).toBeGreaterThan(0);
  expect(invalid.length).toBeGreaterThan(0);
});

it("accepts every valid example", async () => {
  const validate = await loadValidator();
  const examples = await loadExamples("valid");
  for (const example of examples) {
    const valid = validate(example.data);
    expect(valid, `${example.file}: ${ajvErrors(validate)}`).toBe(true);
  }
});

it("rejects every invalid example", async () => {
  const validate = await loadValidator();
  const examples = await loadExamples("invalid");
  for (const example of examples) {
    const valid = validate(example.data);
    expect(valid, `${example.file} should be rejected`).toBe(false);
  }
});

it("rejects channels that are not 1..8 in order", async () => {
  const validate = await loadValidator();
  const [base] = await loadExamples("valid");
  expect(base).toBeDefined();
  const shifted = structuredClone(base.data) as { channels?: Array<{ channel: number }> };
  if (shifted.channels) {
    shifted.channels = shifted.channels.map((item, index) => ({
      ...item,
      channel: index + 2,
    }));
  }
  expect(validate(shifted), "channels must stay in 1..8 order").toBe(false);
});

it("rejects duplicate channel numbers", async () => {
  const validate = await loadValidator();
  const [base] = await loadExamples("valid");
  expect(base).toBeDefined();
  const duplicated = structuredClone(base.data) as { channels?: Array<Record<string, unknown>> };
  if (duplicated.channels && duplicated.channels.length > 1) {
    duplicated.channels[1] = { ...duplicated.channels[0] };
  }
  expect(validate(duplicated), "duplicate channels must be rejected").toBe(false);
});

function ajvErrors(validate: ValidateFn): string {
  return (validate.errors ?? []).map((error) => `${error.instancePath} ${error.message ?? ""}`).join("; ");
}
