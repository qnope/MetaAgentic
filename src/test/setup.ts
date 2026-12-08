// Runs before each test file: the jest-dom matchers, a stand-in for the layout methods jsdom lacks, and an empty
// document after each test.
import '@testing-library/jest-dom/vitest';
import { cleanup } from '@testing-library/react';
import { afterEach } from 'vitest';

// jsdom does no layout: scrolling an element into view does nothing, unless a test spies on it.
Element.prototype.scrollIntoView ??= () => {};

afterEach(() => {
  cleanup();
});
