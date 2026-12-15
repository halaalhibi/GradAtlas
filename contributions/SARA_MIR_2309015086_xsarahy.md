# Contribution — Sara Mir

I worked on adding tests to the GradAtlas project. The tests help check that different parts of the project work as expected.

I added sample test data so the tests can run without downloading the real survey data. I also wrote tests to check:

- That the project accepts valid inputs and reports invalid ones.
- How survey rows are cleaned, including repeated rows and rows with missing information.
- That the project can save and read its data.
- That the ranking and analytics services return results.
- That the web pages, API, and command-line tools work correctly.

I ran the full test suite using `pytest`. All 17 tests passed. I also put the test changes on a separate branch and prepared them for a pull request.