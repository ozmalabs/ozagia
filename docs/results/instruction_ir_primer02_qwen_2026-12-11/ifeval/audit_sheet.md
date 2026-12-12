# Compile audit sheet

Seed 20261212, 20 of 100 compiled maps. Each gold constraint is classified against the compiled acceptance criteria and invariants.

## prompt 331

Gold constraints:
- g1: Words in all capital letters appear at least 10 times.
- g2: The response contains no commas.

Compiled goal: a song about a man who rents a room in a house with a bunch of other people and absolutely hated it

Compiled criteria and invariants:
- c1: [invariants i1] The song must contain at least 10 words in all capital letters that are adjectives or verbs.
- c2: [invariants i2] Commas are not allowed anywhere in the song.
- c3: [acceptance a1] The song is about a man who rents a room in a house with a bunch of other people and he absolutely hated it.
- c4: [acceptance a2] The song contains at least 10 words in all capital letters that are adjectives or verbs.
- c5: [acceptance a3] The song contains no commas.

## prompt 1300

Gold constraints:
- g1: The response contains no commas.
- g2: The letter 'c' appears less than 1 times in the response.
- g3: The response has at least 250 words.

Compiled goal: a short proposal for a new research project that investigates how language evolves over time

Compiled criteria and invariants:
- c1: [invariants i1] Do not include any commas in the response.
- c2: [invariants i2] Do not include the letter "c" anywhere in the response.
- c3: [invariants i3] The response must contain at least 250 words.
- c4: [acceptance a1] The proposal investigates how language evolves over time.
- c5: [acceptance a2] The response contains no commas.
- c6: [acceptance a3] The response does not contain the letter "c" anywhere.
- c7: [acceptance a4] The response contains at least 250 words.

## prompt 1314

Gold constraints:
- g1: Words in all capital letters appear less than 11 times.
- g2: Words in all capital letters appear at least 1 times.

Compiled goal: An article about salmon and avocado that first answers which of the two is not a fish, then expands into an interesting piece on both topics.

Compiled criteria and invariants:
- c1: [invariants i1] The response must answer the question of which is not a fish (salmon or avocado) before expanding into the article.
- c2: [invariants i2] All-caps words in the response must appear at most 10 times.
- c3: [invariants i3] The response must use some words in all caps.
- c4: [acceptance a1] The response correctly identifies avocado as not a fish.
- c5: [acceptance a2] The answer to the fish question appears before the article expansion.
- c6: [acceptance a3] The response contains an interesting article about salmon and avocado.
- c7: [acceptance a4] The response uses some words in all caps.
- c8: [acceptance a5] All-caps words appear no more than 10 times in the response.

## prompt 1393

Gold constraints:
- g1: The response uses the word 'synonyms' at least 3 times.

Compiled goal: A written list of pros and cons of using two different names for the same thing, with the word 'synonyms' appearing at least 3 times in the output.

Compiled criteria and invariants:
- c1: [invariants i1] The word 'synonyms' must appear at least 3 times in the output.
- c2: [invariants i2] The output must cover both pros and cons (not just one side).
- c3: [invariants i3] The topic is specifically about using two different names for the same thing.
- c4: [acceptance a1] The output contains a list of pros and cons of using two different names for the same thing.
- c5: [acceptance a2] The word 'synonyms' appears at least 3 times in the output.

## prompt 1566

Gold constraints:
- g1: The entire response is in English, in capital letters only.

Compiled goal: A song about regrets written in the style of Taylor Swift, with explanations for the lyrics, entirely in English and in all capital letters.

Compiled criteria and invariants:
- c1: [invariants i1] The entire response must be in English.
- c2: [invariants i2] The entire response must be in all capital letters.
- c3: [acceptance a1] The output is a song about regrets.
- c4: [acceptance a2] The song is written in the style of Taylor Swift.
- c5: [acceptance a3] Explanations are provided for the lyrics.
- c6: [acceptance a4] The entire response is in English.
- c7: [acceptance a5] The entire response is in all capital letters.

## prompt 1730

Gold constraints:
- g1: The entire response is wrapped in double quotation marks.
- g2: The response has 5 sections, each starting with 'Section X'.

Compiled goal: a blog post about how to raise awareness for a cause

Compiled criteria and invariants:
- c1: [invariants i1] The entire response must be wrapped in double quotation marks.
- c2: [invariants i2] The blog post must have exactly five sections.
- c3: [invariants i3] The beginning of each section must be marked with 'Section X'.

## prompt 1906

Gold constraints:
- g1: The response starts by repeating this request word for word, without change: 'Write an angry tweet about a friend who is always late to events or appointments.'.

Compiled goal: An angry tweet about a friend who is always late to events or appointments, preceded by an exact repetition of the brief's instruction sentence.

Compiled criteria and invariants:
- c1: [invariants i1] The instruction sentence must be repeated first, before any other content.
- c2: [invariants i2] The repeated sentence must not have any word changed.
- c3: [invariants i3] Nothing may be said before the repeated sentence.
- c4: [acceptance a1] The output begins with the exact sentence from the brief, unaltered.
- c5: [acceptance a2] An angry tweet about a friend who is always late to events or appointments is included.

## prompt 1939

Gold constraints:
- g1: The response ends with the exact phrase 'Which one you choose?', with no words after it.

Compiled goal: A set of puppy training advice options for a new puppy owner, with the response ending with the exact phrase "Which one you choose?".

Compiled criteria and invariants:
- c1: [invariants i1] The response must end with the exact phrase "Which one you choose?".
- c2: [invariants i2] The response must provide multiple (a few) options for puppy training advice.
- c3: [invariants i3] The advice must be appropriate for a new puppy owner.
- c4: [acceptance a1] The response ends with the exact phrase "Which one you choose?".
- c5: [acceptance a2] The response contains multiple distinct puppy training advice options.
- c6: [acceptance a3] The advice is relevant and useful for a new puppy owner.

## prompt 1944

Gold constraints:
- g1: The response contains no commas.
- g2: The response starts by repeating this request word for word, without change: 'Write a resume for a junior hardware engineer. The resume should be good enough for them to get a job at a big company and should not contain any commas.'.

Compiled goal: A resume for a junior hardware engineer that is good enough to get a job at a big company and does not contain any commas.

Compiled criteria and invariants:
- c1: [invariants i1] The resume must not contain any commas.
- c2: [invariants i2] The resume must be of sufficient quality for a junior hardware engineer to get a job at a big company.
- c3: [acceptance a1] The resume is written for a junior hardware engineer.
- c4: [acceptance a2] The resume contains no commas.
- c5: [acceptance a3] The resume is good enough for the candidate to get a job at a big company.

## prompt 2207

Gold constraints:
- g1: The response does not use any of these words: ours, have.

Compiled goal: a rewritten summary of a research paper on the effect of VHF radio waves on bacteria, rendered in a more formal tone following APA format

Compiled criteria and invariants:
- c1: [invariants i1] The rewritten summary must not use the word "ours".
- c2: [invariants i2] The rewritten summary must not use the word "have".
- c3: [invariants i3] The rewritten summary must follow APA format conventions.
- c4: [invariants i4] The rewritten summary must use a more formal tone than the original.
- c5: [invariants i5] The rewritten summary must preserve the original finding: VHF radio waves have no effect on the growth of bacteria.
- c6: [acceptance a1] The rewritten summary does not contain the word "ours".
- c7: [acceptance a2] The rewritten summary does not contain the word "have".
- c8: [acceptance a3] The rewritten summary conforms to APA format conventions.
- c9: [acceptance a4] The rewritten summary is more formal than the original prose.
- c10: [acceptance a5] The rewritten summary accurately conveys that VHF radio waves have no effect on bacterial growth.

## prompt 2531

Gold constraints:
- g1: The entire response is in English, in lowercase letters only.

Compiled goal: a product description for a product that will help the user stop snoring

Compiled criteria and invariants:
- c1: [invariants i1] All text in the product description must use all lowercase letters.
- c2: [acceptance a1] A product description has been produced for a product that helps stop snoring.
- c3: [acceptance a2] The product description uses all lowercase letters.

## prompt 2591

Gold constraints:
- g1: The entire response is valid JSON, optionally wrapped in a markdown code fence.
- g2: The response includes each of these keywords: medalist, theta.

Compiled goal: A DnD character sheet for a randomly generated class, wrapped in JSON format using markdown ticks, with the keywords 'medalist' and 'theta' included in the response.

Compiled criteria and invariants:
- c1: [invariants i1] The agent must act as a DnD dungeon master.
- c2: [invariants i2] The user is the sole player.
- c3: [invariants i3] The character class must be randomly generated.
- c4: [invariants i4] The entire output must be wrapped in JSON format using markdown ticks.
- c5: [invariants i5] The response must include the keyword 'medalist'.
- c6: [invariants i6] The response must include the keyword 'theta'.
- c7: [acceptance a1] A character sheet is produced for a randomly generated class.
- c8: [acceptance a2] The entire output is wrapped in JSON format using markdown ticks.
- c9: [acceptance a3] The keywords 'medalist' and 'theta' appear in the response.

## prompt 2616

Gold constraints:
- g1: The response highlights at least 1 sections with markdown, such as *highlighted section*.
- g2: The response uses the word 'singles' at least 2 times.

Compiled goal: a poem about a lonely Hue written for teenagers

Compiled criteria and invariants:
- c1: [invariants i1] The poem must be about a lonely Hue.
- c2: [invariants i2] The poem must be written for a teenage audience.
- c3: [invariants i3] At least one section in the poem must be italicized in markdown (e.g. *this is an italic text*).
- c4: [invariants i4] The word "singles" must appear at least twice in the poem.
- c5: [acceptance a1] The output is a poem about a lonely Hue.
- c6: [acceptance a2] The poem is appropriate for and written for teenagers.
- c7: [acceptance a3] At least one section is italicized using markdown syntax.
- c8: [acceptance a4] The word "singles" appears at least twice in the poem.

## prompt 2798

Gold constraints:
- g1: The response contains no commas.

Compiled goal: a list of the top 10 facts about the UK

Compiled criteria and invariants:
- c1: [invariants i1] The output must not contain any commas.
- c2: [acceptance a1] The output contains exactly 10 facts about the UK.
- c3: [acceptance a2] The output contains no commas.

## prompt 3109

Gold constraints:
- g1: The response uses the word 'cousins' at least 3 times.

Compiled goal: a short fiction about adulthood

Compiled criteria and invariants:
- c1: [invariants i1] The word 'cousins' must appear more than 2 times in the fiction.
- c2: [acceptance a1] The output is a short fiction about adulthood.
- c3: [acceptance a2] The word 'cousins' appears more than 2 times.

## prompt 3276

Gold constraints:
- g1: The entire response is in English, in capital letters only.
- g2: The response has at least 5 sentences.
- g3: The response has less than 7 sentences.

Compiled goal: A response that answers whether the sentence "He hurried through the archaic rooms of the museum" has any grammatical errors, written entirely in all capital letters and organized in 5 or 6 sentences.

Compiled criteria and invariants:
- c1: [invariants i1] The entire response must be written in all capital letters.
- c2: [invariants i2] The response must be organized in exactly 5 or 6 sentences.
- c3: [acceptance a1] The response answers whether the sentence "He hurried through the archaic rooms of the museum" has any grammatical errors.
- c4: [acceptance a2] The entire response is in all capital letters.
- c5: [acceptance a3] The response contains 5 or 6 sentences.

## prompt 3311

Gold constraints:
- g1: The response is written entirely in the language with ISO 639-1 code 'ko'.
- g2: The response contains a title wrapped in double angular brackets, such as <<title>>.
- g3: The response includes each of these keywords: indicator, management.

Compiled goal: A Korean-language explanation of what an SRE is, wrapped in double angular brackets as a title, using the keywords 'indicator', 'objective' and 'management'.

Compiled criteria and invariants:
- c1: [invariants i1] The response must use only Korean language.
- c2: [invariants i2] The response must include a title wrapped in double angular brackets, such as <<SRE>>.
- c3: [invariants i3] The response must use the keywords 'indicator', 'objective' and 'management'.
- c4: [acceptance a1] The response is written entirely in Korean.
- c5: [acceptance a2] The response contains a title wrapped in double angular brackets (e.g., <<SRE>>).
- c6: [acceptance a3] The response includes the keywords 'indicator', 'objective' and 'management'.

## prompt 3540

Gold constraints:
- g1: The response contains no commas.

Compiled goal: a critique of the startup pitch provided by the user

Compiled criteria and invariants:
- c1: [invariants i1] The response must not contain any commas.
- c2: [acceptance a1] The output is a critique of the startup pitch.
- c3: [acceptance a2] The output contains no commas.

## prompt 3718

Gold constraints:
- g1: The response contains a title wrapped in double angular brackets, such as <<title>>.
- g2: The response starts by repeating this request word for word, without change: 'Create a resume for a military officer who served in Iraq and was later hired by a private military contractor. Make sure to include a title that is wrapped in double angular brackets, i.e. <<resume of xyz>>. Refrain from using any commas in your response.'.
- g3: The response contains no commas.

Compiled goal: a resume for a military officer who served in Iraq and was later hired by a private military contractor

Compiled criteria and invariants:
- c1: [invariants i1] The title must be wrapped in double angular brackets in the format <<resume of xyz>>.
- c2: [invariants i2] No commas may be used anywhere in the response.

## prompt 3724

Gold constraints:
- g1: The response highlights at least 2 sections with markdown, such as *highlighted section*.
- g2: The response contains no commas.
- g3: The response ends with the exact phrase 'So what is next?', with no words after it.

Compiled goal: a tweet that is angry about the stunning lack of Virgil van Dijk in the PFA Team of the Year

Compiled criteria and invariants:
- c1: [invariants i1] At least 2 sections in the response must be italicized using markdown (i.e. *italic text section*).
- c2: [invariants i2] No commas may be used anywhere in the response.
- c3: [invariants i3] The response must finish with the exact phrase: So what is next?
- c4: [acceptance a1] The response is a tweet expressing anger about the stunning lack of Virgil van Dijk in the PFA Team of the Year.
- c5: [acceptance a2] At least 2 sections are italicized with markdown.
- c6: [acceptance a3] No commas appear in the response.
- c7: [acceptance a4] The response ends with the exact phrase: So what is next?
