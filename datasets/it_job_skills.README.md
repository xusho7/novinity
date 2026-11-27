# IT job skills dataset

- Source: [IT Job Roles, Skills, and Certifications Dataset](https://huggingface.co/datasets/Sinchana07/IT_Job_Roles_Skills_Certifications_Dataset) by Sinchana07.
- License: MIT, as declared in the [pinned dataset card](https://huggingface.co/datasets/Sinchana07/IT_Job_Roles_Skills_Certifications_Dataset/blob/945a52599a4f6f985ff486533832670a9dfaa8b2/README.md).
- Revision: `945a52599a4f6f985ff486533832670a9dfaa8b2`.
- Source file: [Top_207_IT_Job_Roles_Skills_Dataset.csv](https://huggingface.co/datasets/Sinchana07/IT_Job_Roles_Skills_Certifications_Dataset/resolve/945a52599a4f6f985ff486533832670a9dfaa8b2/Top_207_IT_Job_Roles_Skills_Dataset.csv).
- Source SHA-256: `0d0b8b1ec36e06486dca0318ae182a672c7617370ce4f6e572d24fb222ba396e`.
- Extract SHA-256: `e5baa3330857c50c66da5515d65700de709e9f9ba7aa007880ebb0f04daa7b3e`.

The extract contains only the `Skills` column. Read the source as CSV,
select that column for every record in order, and write it as a one-column
UTF-8 CSV. Keep blank cells as quoted empty fields so they remain records.

There are 207 data rows, excluding the header. Two cells are empty
(data rows 4, 196, counted from 1). Splitting cells on
commas, trimming surrounding whitespace, ignoring blanks, and deduplicating
case-insensitively yields 422 distinct skill strings. These transformations
are for counting only. The extract preserves the original cell values.

For a future PostgreSQL import, review the distinct strings against the
existing catalog's canonical terms and aliases. Preserve existing privacy
metadata and review ambiguous or generic entries before adding them.
