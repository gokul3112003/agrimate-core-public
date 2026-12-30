/** @type {import('ts-jest').JestConfigWithTsJest} */
module.exports = {
    preset: 'ts-jest',
    testEnvironment: 'node',
    testMatch: ['<rootDir>/tests/*.test.ts'],  // tests/pg/ needs a real database: npm run test:pg
    setupFiles: ['<rootDir>/tests/setup-env.ts'],
    collectCoverageFrom: ['src/**/*.ts'],
    coverageReporters: ['text-summary', 'text', 'json-summary'],
};
