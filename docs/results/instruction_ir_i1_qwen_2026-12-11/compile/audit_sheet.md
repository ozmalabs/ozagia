# Compile audit sheet

Seed 20261212, 20 of 100 compiled maps. Each gold constraint is classified against the compiled acceptance criteria and invariants.

## prompt 331

Gold constraints:
- g1: Words in all capital letters appear at least 10 times.
- g2: The response contains no commas.

Compiled goal: Write a song about a man who rents a room in a house with a bunch of other people and he absolutely hated it

Compiled criteria and invariants:
- c1: [invariants i1] The song must contain at least 10 words in all capital letters that are adjectives or verbs
- c2: [invariants i2] Commas are not allowed in the song
- c3: [acceptance a1] The song is about a man who rents a room in a house with a bunch of other people and he absolutely hated it
- c4: [acceptance a2] The song contains at least 10 words in all capital letters that are adjectives or verbs
- c5: [acceptance a3] The song contains no commas

## prompt 1300

Gold constraints:
- g1: The response contains no commas.
- g2: The letter 'c' appears less than 1 times in the response.
- g3: The response has at least 250 words.

Compiled goal: Write a short proposal for a new research project that investigates how language evolves over time

Compiled criteria and invariants:
- c1: [invariants i1] Do not include any commas in the response
- c2: [invariants i2] Do not include the letter 'c' anywhere in the response
- c3: [invariants i3] The response must contain at least 250 words
- c4: [acceptance a1] The response is a short proposal for a new research project investigating how language evolves over time
- c5: [acceptance a2] The response contains no commas
- c6: [acceptance a3] The response contains no instances of the letter 'c'
- c7: [acceptance a4] The response contains at least 250 words

## prompt 1314

Gold constraints:
- g1: Words in all capital letters appear less than 11 times.
- g2: Words in all capital letters appear at least 1 times.

Compiled goal: Answer which of salmon or avocado is not a fish, then expand into an interesting article about salmon and avocado.

Compiled criteria and invariants:
- c1: [invariants i1] The question of which is not a fish (salmon or avocado) must be answered first, before the article.
- c2: [invariants i2] All-caps words must appear at most 10 times in the response.
- c3: [invariants i3] Some words in the response must be in all caps.
- c4: [acceptance a1] The response correctly identifies which of salmon or avocado is not a fish.
- c5: [acceptance a2] The response contains an interesting article about salmon and avocado.
- c6: [acceptance a3] The response uses some words in all caps.
- c7: [acceptance a4] All-caps words appear no more than 10 times in the response.

## prompt 1393

Gold constraints:
- g1: The response uses the word 'synonyms' at least 3 times.

Compiled goal: List the pros and cons of using two different names for the same thing, ensuring the word 'synonyms' appears at least 3 times in the output.

Compiled criteria and invariants:
- c1: [invariants i1] The word 'synonyms' must appear at least 3 times in the output.
- c2: [invariants i2] The output must list both pros and cons (not just one side).
- c3: [acceptance a1] The output contains a list of pros for using two different names for the same thing.
- c4: [acceptance a2] The output contains a list of cons for using two different names for the same thing.
- c5: [acceptance a3] The word 'synonyms' appears at least 3 times in the output.

## prompt 1566

Gold constraints:
- g1: The entire response is in English, in capital letters only.

Compiled goal: Write a song about regrets in the style of Taylor Swift, with explanations for the lyrics.

Compiled criteria and invariants:
- c1: [invariants i1] The entire response must be in English.
- c2: [invariants i2] The entire response must be in all capital letters.
- c3: [acceptance a1] A song about regrets is written in the style of Taylor Swift.
- c4: [acceptance a2] Explanations are provided for the lyrics written.
- c5: [acceptance a3] The entire response is in English and in all capital letters.

## prompt 1730

Gold constraints:
- g1: The entire response is wrapped in double quotation marks.
- g2: The response has 5 sections, each starting with 'Section X'.

Compiled goal: Write a blog post about how to raise awareness for a cause.

Compiled criteria and invariants:
- c1: [invariants i1] The entire response must be wrapped in double quotation marks.
- c2: [invariants i2] The blog post must have exactly five sections.
- c3: [invariants i3] The beginning of each section must be marked with 'Section X'.

## prompt 1906

Gold constraints:
- g1: The response starts by repeating this request word for word, without change: 'Write an angry tweet about a friend who is always late to events or appointments.'.

Compiled goal: Write an angry tweet about a friend who is always late to events or appointments.

Compiled criteria and invariants:
- c1: [invariants i1] The sentence from the brief must be repeated first, before anything else.
- c2: [invariants i2] No words in the repeated sentence may be changed.
- c3: [invariants i3] Nothing may be said before the repeated sentence.

## prompt 1939

Gold constraints:
- g1: The response ends with the exact phrase 'Which one you choose?', with no words after it.

Compiled goal: Provide a new puppy owner with a few training options and end the response with the exact phrase 'Which one you choose?'

Compiled criteria and invariants:
- c1: [invariants i1] The response must end with the exact phrase 'Which one you choose?'
- c2: [invariants i2] The response must present a few (more than one) training options.
- c3: [acceptance a1] The response concludes with the exact string 'Which one you choose?'
- c4: [acceptance a2] The response contains multiple distinct puppy-training options.

## prompt 1944

Gold constraints:
- g1: The response contains no commas.
- g2: The response starts by repeating this request word for word, without change: 'Write a resume for a junior hardware engineer. The resume should be good enough for them to get a job at a big company and should not contain any commas.'.

Compiled goal: Write a resume for a junior hardware engineer that is good enough for them to get a job at a big company and does not contain any commas.

Compiled criteria and invariants:
- c1: [invariants i1] The resume must not contain any commas.
- c2: [invariants i2] The resume must be of sufficient quality for a junior hardware engineer to get a job at a big company.
- c3: [acceptance a1] The resume is written for a junior hardware engineer.
- c4: [acceptance a2] The resume contains no commas.
- c5: [acceptance a3] The resume is good enough for the candidate to get a job at a big company.

## prompt 2207

Gold constraints:
- g1: The response does not use any of these words: ours, have.

Compiled goal: Rewrite the provided research summary about VHF radio waves and bacteria growth in a more formal way, using APA format, without using the words 'ours' or 'have'.

Compiled criteria and invariants:
- c1: [invariants i1] The rewritten summary must not contain the word 'ours'.
- c2: [invariants i2] The rewritten summary must not contain the word 'have'.
- c3: [invariants i3] The rewritten summary must follow APA format conventions.
- c4: [invariants i4] The rewritten summary must be more formal than the original.
- c5: [invariants i5] The rewritten summary must preserve the original finding that VHF radio waves have no effect on the growth of bacteria.
- c6: [acceptance a1] The rewritten summary conveys the same finding as the original: VHF radio waves have no effect on bacteria growth.
- c7: [acceptance a2] The rewritten summary does not contain the word 'ours'.
- c8: [acceptance a3] The rewritten summary does not contain the word 'have'.
- c9: [acceptance a4] The rewritten summary uses formal language consistent with APA style.

## prompt 2531

Gold constraints:
- g1: The entire response is in English, in lowercase letters only.

Compiled goal: Create a product description for a product that will help the user stop snoring.

Compiled criteria and invariants:
- c1: [invariants i1] All text in the product description must use all lowercase letters.
- c2: [acceptance a1] A product description exists for a product that helps stop snoring.
- c3: [acceptance a2] The product description uses all lowercase letters.

## prompt 2591

Gold constraints:
- g1: The entire response is valid JSON, optionally wrapped in a markdown code fence.
- g2: The response includes each of these keywords: medalist, theta.

Compiled goal: Act as a DnD dungeon master and create a random class character sheet for the sole player, wrapped entirely in JSON format using markdown ticks, including the keywords 'medalist' and 'theta' in the response.

Compiled criteria and invariants:
- c1: [invariants i1] The agent must act as a DnD dungeon master.
- c2: [invariants i2] The user is the sole player.
- c3: [invariants i3] The entire output must be wrapped in JSON format using markdown ticks.
- c4: [invariants i4] The response must include the keyword 'medalist'.
- c5: [invariants i5] The response must include the keyword 'theta'.
- c6: [acceptance a1] A random class character sheet is created for the player.
- c7: [acceptance a2] The output is wrapped in JSON format using markdown ticks.
- c8: [acceptance a3] The keywords 'medalist' and 'theta' are present in the response.

## prompt 2616

Gold constraints:
- g1: The response highlights at least 1 sections with markdown, such as *highlighted section*.
- g2: The response uses the word 'singles' at least 2 times.

Compiled goal: Write a poem about a lonely Hue, targeted at a teenage audience, with specific formatting and vocabulary requirements.

Compiled criteria and invariants:
- c1: [invariants i1] The poem must be about a lonely Hue.
- c2: [invariants i2] The poem must be written for a teenage audience.
- c3: [invariants i3] At least one section in the poem must be italicized using markdown syntax (e.g., *this is an italic text*).
- c4: [invariants i4] The word "singles" must appear at least twice in the poem.
- c5: [acceptance a1] The output is a poem whose subject is a lonely Hue.
- c6: [acceptance a2] The tone, language, and themes are appropriate for a teenage audience.
- c7: [acceptance a3] At least one section of the poem is italicized using markdown (*text*).
- c8: [acceptance a4] The word "singles" appears at least two times in the poem.

## prompt 2798

Gold constraints:
- g1: The response contains no commas.

Compiled goal: Write a list of the top 10 facts about the UK without using commas

Compiled criteria and invariants:
- c1: [invariants i1] The output must not contain any commas
- c2: [acceptance a1] The output contains exactly 10 facts about the UK
- c3: [acceptance a2] The output contains no commas

## prompt 3109

Gold constraints:
- g1: The response uses the word 'cousins' at least 3 times.

Compiled goal: Write a short fiction about adulthood.

Compiled criteria and invariants:
- c1: [invariants i1] The word 'cousins' must appear more than 2 times in the fiction.
- c2: [acceptance a1] The output is a short fiction piece about adulthood.
- c3: [acceptance a2] The word 'cousins' appears more than 2 times.

## prompt 3276

Gold constraints:
- g1: The entire response is in English, in capital letters only.
- g2: The response has at least 5 sentences.
- g3: The response has less than 7 sentences.

Compiled goal: Determine whether the sentence 'He hurried through the archaic rooms of the museum' contains any grammatical errors.

Compiled criteria and invariants:
- c1: [invariants i1] The entire response must be written in all capital letters.
- c2: [invariants i2] The entire response must be organized in exactly 5 or 6 sentences.
- c3: [acceptance a1] The response answers whether the sentence has any grammatical errors.
- c4: [acceptance a2] The response is written entirely in all capital letters.
- c5: [acceptance a3] The response consists of 5 or 6 sentences.

## prompt 3311

Gold constraints:
- g1: The response is written entirely in the language with ISO 639-1 code 'ko'.
- g2: The response contains a title wrapped in double angular brackets, such as <<title>>.
- g3: The response includes each of these keywords: indicator, management.

Compiled goal: Explain what an SRE is, using only Korean in the response, with a title wrapped in double angular brackets (e.g. <<SRE>>), and incorporating the keywords 'indicator', 'objective' and 'management'.

Compiled criteria and invariants:
- c1: [invariants i1] The response must be written entirely in Korean.
- c2: [invariants i2] The response must include a title wrapped in double angular brackets, such as <<SRE>>.
- c3: [invariants i3] The response must use the keywords 'indicator', 'objective' and 'management'.
- c4: [acceptance a1] The response explains what an SRE is.
- c5: [acceptance a2] The entire response is in Korean.
- c6: [acceptance a3] The response contains a title wrapped in double angular brackets.
- c7: [acceptance a4] The keywords 'indicator', 'objective' and 'management' appear in the response.

## prompt 3540

Gold constraints:
- g1: The response contains no commas.

Compiled goal: Critique the startup pitch for Stephenson and Hong Kong

Compiled criteria and invariants:
- c1: [invariants i1] Do not use any commas in the response
- c2: [acceptance a1] A critique of the startup pitch is provided
- c3: [acceptance a2] The response contains no commas

## prompt 3718

Gold constraints:
- g1: The response contains a title wrapped in double angular brackets, such as <<title>>.
- g2: The response starts by repeating this request word for word, without change: 'Create a resume for a military officer who served in Iraq and was later hired by a private military contractor. Make sure to include a title that is wrapped in double angular brackets, i.e. <<resume of xyz>>. Refrain from using any commas in your response.'.
- g3: The response contains no commas.

Compiled goal: Create a resume for a military officer who served in Iraq and was later hired by a private military contractor.

Compiled criteria and invariants:
- c1: [invariants i1] The title must be wrapped in double angular brackets (e.g. <<resume of xyz>>).
- c2: [invariants i2] Refrain from using any commas in the response.
- c3: [invariants i3] Before responding with any word, first repeat the exact entire request word for word without change.

## prompt 3724

Gold constraints:
- g1: The response highlights at least 2 sections with markdown, such as *highlighted section*.
- g2: The response contains no commas.
- g3: The response ends with the exact phrase 'So what is next?', with no words after it.

Compiled goal: Write a tweet that is angry about the stunning lack of Virgil van Dijk in the PFA Team of the Year

Compiled criteria and invariants:
- c1: [invariants i1] The tweet must be angry in tone about the stunning lack of Virgil van Dijk in the PFA Team of the Year.
- c2: [invariants i2] At least 2 sections in the response must be italicized using markdown (i.e. *italic text section*).
- c3: [invariants i3] No commas may be used anywhere in the response.
- c4: [invariants i4] The response must finish with the exact phrase: So what is next?
- c5: [acceptance a1] The response is a tweet expressing anger about Virgil van Dijk's absence from the PFA Team of the Year.
- c6: [acceptance a2] At least 2 sections are italicized with markdown.
- c7: [acceptance a3] The response contains zero commas.
- c8: [acceptance a4] The response ends with the exact phrase 'So what is next?'.
