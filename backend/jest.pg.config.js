/**
 * Integration tests against a real Postgres 16 (ADR-0010). Needs PG_TEST_URL,
 * a database the tests may wipe, e.g.
 *   PG_TEST_URL=postgres://postgres@127.0.0.1:5432/agrimate_test npm run test:pg
 * @type {import('ts-jest').JestConfigWithTsJest}
 */
module.exports = {
    preset: 'ts-jest',
    testEnvironment: 'node',
    testMatch: ['<rootDir>/tests/pg/**/*.test.ts'],
    setupFiles: ['<rootDir>/tests/pg/env.ts'],
    collectCoverageFrom: ['src/**/*.ts'],
    coverageReporters: ['text-summary', 'json-summary'],
    maxWorkers: 1,
    testTimeout: 30000,
};
