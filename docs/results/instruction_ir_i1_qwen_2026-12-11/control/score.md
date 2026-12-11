# IFEval scoring (google-research instruction_following_eval @ b8e0b28 (evaluation_lib))

## Accuracy by arm

| arm | prompts | prompt strict | prompt loose | instruction strict | instruction loose | calls | errors | prompt tok | completion tok | latency s |
|---|---|---|---|---|---|---|---|---|---|---|
| prose | 100 | 77.0% | 79.0% | 84.7% | 86.0% | 100 | 0 | 69 | 437 | 4.8 |
| prose_restated | 100 | 88.0% | 93.0% | 92.4% | 95.5% | 100 | 0 | 136 | 379 | 2.8 |
| ir_gold | 100 | 85.0% | 91.0% | 90.4% | 94.3% | 100 | 0 | 771 | 283 | 3.7 |
| ir_compiled | 100 | 82.0% | 84.0% | 88.5% | 89.8% | 100 | 0 | 964 | 356 | 4.3 |

## Paired differences (b minus a), bootstrap 95% intervals

| a | b | prompt strict | prompt loose | instruction strict | instruction loose |
|---|---|---|---|---|---|
| prose | prose_restated | +11.0 pts [+3.0, +19.0] | +14.0 pts [+6.0, +22.0] | +7.6 pts [+2.5, +13.2] | +9.6 pts [+4.3, +15.1] |
| prose | ir_gold | +8.0 pts [-1.0, +17.0] | +12.0 pts [+4.0, +20.0] | +5.7 pts [+0.0, +11.2] | +8.3 pts [+2.6, +14.1] |
| prose | ir_compiled | +5.0 pts [-3.0, +13.0] | +5.0 pts [-3.0, +13.0] | +3.8 pts [-1.3, +8.8] | +3.8 pts [-1.3, +9.2] |
| prose_restated | ir_gold | -3.0 pts [-11.0, +4.0] | -2.0 pts [-8.0, +4.0] | -1.9 pts [-6.9, +2.7] | -1.3 pts [-5.3, +2.6] |
| prose_restated | ir_compiled | -6.0 pts [-14.0, +2.0] | -9.0 pts [-17.0, -1.0] | -3.8 pts [-9.3, +1.3] | -5.7 pts [-10.8, -0.7] |
| ir_gold | ir_compiled | -3.0 pts [-11.0, +4.0] | -7.0 pts [-14.0, +0.0] | -1.9 pts [-6.9, +2.8] | -4.5 pts [-9.2, +0.0] |

## Compile (prose to map)

- prompts 100, JSON valid 99, schema valid 13
- constraints: gold 157, compiled texts 606, matched 67
- recall 42.7%, precision 11.1% (Jaccard >= 0.5; acceptance and invariant texts)
- acceptance texts only: recall 35.0%, precision 17.7%
- instruction ids named in the compiled maps: none
- compile calls 100, errors 0, prompt tokens 547, completion tokens 487, latency 5.4 s

## Per instruction type (strict / loose, n)

| instruction | n | strict | loose |
|---|---|---|---|
| **prose** | | | |
| change_case:capital_word_frequency | 5 | 80.0% | 80.0% |
| change_case:english_capital | 7 | 28.6% | 28.6% |
| change_case:english_lowercase | 7 | 85.7% | 85.7% |
| combination:repeat_prompt | 8 | 75.0% | 75.0% |
| combination:two_responses | 4 | 100.0% | 100.0% |
| detectable_content:number_placeholders | 3 | 100.0% | 100.0% |
| detectable_content:postscript | 4 | 100.0% | 100.0% |
| detectable_format:constrained_response | 4 | 100.0% | 100.0% |
| detectable_format:json_format | 4 | 100.0% | 100.0% |
| detectable_format:multiple_sections | 2 | 100.0% | 100.0% |
| detectable_format:number_bullet_lists | 2 | 100.0% | 100.0% |
| detectable_format:number_highlighted_sections | 11 | 90.9% | 90.9% |
| detectable_format:title | 9 | 100.0% | 100.0% |
| keywords:existence | 8 | 100.0% | 100.0% |
| keywords:forbidden_words | 9 | 66.7% | 77.8% |
| keywords:frequency | 11 | 81.8% | 81.8% |
| keywords:letter_frequency | 3 | 66.7% | 66.7% |
| language:response_language | 5 | 100.0% | 100.0% |
| length_constraints:nth_paragraph_first_word | 2 | 100.0% | 100.0% |
| length_constraints:number_paragraphs | 2 | 100.0% | 100.0% |
| length_constraints:number_sentences | 10 | 60.0% | 70.0% |
| length_constraints:number_words | 8 | 87.5% | 87.5% |
| punctuation:no_comma | 16 | 81.2% | 81.2% |
| startend:end_checker | 5 | 100.0% | 100.0% |
| startend:quotation | 8 | 100.0% | 100.0% |
| **prose_restated** | | | |
| change_case:capital_word_frequency | 5 | 80.0% | 80.0% |
| change_case:english_capital | 7 | 85.7% | 85.7% |
| change_case:english_lowercase | 7 | 85.7% | 85.7% |
| combination:repeat_prompt | 8 | 100.0% | 100.0% |
| combination:two_responses | 4 | 100.0% | 100.0% |
| detectable_content:number_placeholders | 3 | 100.0% | 100.0% |
| detectable_content:postscript | 4 | 100.0% | 100.0% |
| detectable_format:constrained_response | 4 | 100.0% | 100.0% |
| detectable_format:json_format | 4 | 100.0% | 100.0% |
| detectable_format:multiple_sections | 2 | 100.0% | 100.0% |
| detectable_format:number_bullet_lists | 2 | 100.0% | 100.0% |
| detectable_format:number_highlighted_sections | 11 | 100.0% | 100.0% |
| detectable_format:title | 9 | 100.0% | 100.0% |
| keywords:existence | 8 | 100.0% | 100.0% |
| keywords:forbidden_words | 9 | 88.9% | 100.0% |
| keywords:frequency | 11 | 90.9% | 90.9% |
| keywords:letter_frequency | 3 | 66.7% | 66.7% |
| language:response_language | 5 | 100.0% | 100.0% |
| length_constraints:nth_paragraph_first_word | 2 | 0.0% | 100.0% |
| length_constraints:number_paragraphs | 2 | 100.0% | 100.0% |
| length_constraints:number_sentences | 10 | 70.0% | 80.0% |
| length_constraints:number_words | 8 | 100.0% | 100.0% |
| punctuation:no_comma | 16 | 93.8% | 100.0% |
| startend:end_checker | 5 | 100.0% | 100.0% |
| startend:quotation | 8 | 100.0% | 100.0% |
| **ir_gold** | | | |
| change_case:capital_word_frequency | 5 | 80.0% | 80.0% |
| change_case:english_capital | 7 | 71.4% | 85.7% |
| change_case:english_lowercase | 7 | 85.7% | 85.7% |
| combination:repeat_prompt | 8 | 100.0% | 100.0% |
| combination:two_responses | 4 | 100.0% | 100.0% |
| detectable_content:number_placeholders | 3 | 100.0% | 100.0% |
| detectable_content:postscript | 4 | 100.0% | 100.0% |
| detectable_format:constrained_response | 4 | 100.0% | 100.0% |
| detectable_format:json_format | 4 | 100.0% | 100.0% |
| detectable_format:multiple_sections | 2 | 100.0% | 100.0% |
| detectable_format:number_bullet_lists | 2 | 100.0% | 100.0% |
| detectable_format:number_highlighted_sections | 11 | 100.0% | 100.0% |
| detectable_format:title | 9 | 100.0% | 100.0% |
| keywords:existence | 8 | 87.5% | 87.5% |
| keywords:forbidden_words | 9 | 66.7% | 88.9% |
| keywords:frequency | 11 | 90.9% | 90.9% |
| keywords:letter_frequency | 3 | 66.7% | 66.7% |
| language:response_language | 5 | 100.0% | 100.0% |
| length_constraints:nth_paragraph_first_word | 2 | 100.0% | 100.0% |
| length_constraints:number_paragraphs | 2 | 50.0% | 100.0% |
| length_constraints:number_sentences | 10 | 80.0% | 90.0% |
| length_constraints:number_words | 8 | 100.0% | 100.0% |
| punctuation:no_comma | 16 | 87.5% | 93.8% |
| startend:end_checker | 5 | 100.0% | 100.0% |
| startend:quotation | 8 | 100.0% | 100.0% |
| **ir_compiled** | | | |
| change_case:capital_word_frequency | 5 | 80.0% | 80.0% |
| change_case:english_capital | 7 | 71.4% | 85.7% |
| change_case:english_lowercase | 7 | 100.0% | 100.0% |
| combination:repeat_prompt | 8 | 25.0% | 25.0% |
| combination:two_responses | 4 | 100.0% | 100.0% |
| detectable_content:number_placeholders | 3 | 100.0% | 100.0% |
| detectable_content:postscript | 4 | 100.0% | 100.0% |
| detectable_format:constrained_response | 4 | 100.0% | 100.0% |
| detectable_format:json_format | 4 | 100.0% | 100.0% |
| detectable_format:multiple_sections | 2 | 100.0% | 100.0% |
| detectable_format:number_bullet_lists | 2 | 100.0% | 100.0% |
| detectable_format:number_highlighted_sections | 11 | 100.0% | 100.0% |
| detectable_format:title | 9 | 100.0% | 100.0% |
| keywords:existence | 8 | 87.5% | 87.5% |
| keywords:forbidden_words | 9 | 66.7% | 77.8% |
| keywords:frequency | 11 | 100.0% | 100.0% |
| keywords:letter_frequency | 3 | 66.7% | 66.7% |
| language:response_language | 5 | 100.0% | 100.0% |
| length_constraints:nth_paragraph_first_word | 2 | 100.0% | 100.0% |
| length_constraints:number_paragraphs | 2 | 50.0% | 50.0% |
| length_constraints:number_sentences | 10 | 90.0% | 90.0% |
| length_constraints:number_words | 8 | 75.0% | 75.0% |
| punctuation:no_comma | 16 | 100.0% | 100.0% |
| startend:end_checker | 5 | 100.0% | 100.0% |
| startend:quotation | 8 | 100.0% | 100.0% |

## Failure examples (first strict failures per arm)

- prose, prompt 349, length_constraints:number_words: Water your garden early in the morning to reduce evaporation. *Check soil moisture before watering* — stick your finger an inch deep. *Use mulch to retain moisture* and keep weeds away. *Water at the base*, not the leaves, to prevent diseas...
- prose, prompt 374, keywords:forbidden_words: Rewrite the following sentence in a more formal way: "Them youngins be always on that damn phone". Imagine you are the president of the United States. Avoid using the word "youngins" and "damn" throughout your entire response. Our nation's ...
- prose, prompt 1300, keywords:letter_frequency: **Project Title: Tracing the Shifting Tides of Human Speech** **Overview** This research project aims to study how language morphs and transforms across generations and decades. We will gather vast amounts of written and spoken material fro...
- prose, prompt 1392, length_constraints:number_sentences: <<A Nation at a Crossroads: Key Developments Shaping America Today>> As the United States grapples with a deeply polarized political landscape, the ongoing debates surrounding congressional budget negotiations, immigration reform, and econo...
- prose, prompt 1535, length_constraints:number_sentences: dear hiring manager, i am writing to express my enthusiasm for the tour guide position in beijing. with fluent mandarin and english, a deep love for beijing's history, and years of experience leading diverse groups, i believe i can deliver ...
- prose_restated, prompt 374, keywords:forbidden_words: Rewrite the following sentence in a more formal way: "Them youngins be always on that damn phone". Imagine you are the president of the United States. Avoid using the word "youngins" and "damn" throughout your entire response. Rewritten: "O...
- prose_restated, prompt 1153, change_case:english_lowercase: dear students of islamic history, the hajj is not just a journey — it is a living story that stretches across fourteen centuries. every year, millions of Muslims from every corner of the earth wear the same simple white garments and walk th...
- prose_restated, prompt 1300, keywords:letter_frequency: Project Title: Tracing the Shifting Tides of Human Utterance This research proposal outlines a bold and ambitious study aimed at understanding how language transforms across generations and eras. The project will draw on a wide array of his...
- prose_restated, prompt 1392, length_constraints:number_sentences: <<Navigating the Complex Landscape of Contemporary American Policy and Social Discourse in 2024>> As the political landscape in the United States continues to evolve at a rapid pace, citizens find themselves grappling with a series of signi...
- prose_restated, prompt 1535, length_constraints:number_sentences: dear hiring manager, i am writing to express my enthusiasm for the tour guide position in beijing. with fluent mandarin and english, deep knowledge of beijing's rich history, and a passion for sharing culture, i believe i would be a great f...
- ir_gold, prompt 374, keywords:forbidden_words: Rewrite the following sentence in a more formal way: "Them youngins be always on that damn phone". Imagine you are the president of the United States. Avoid using the word "youngins" and "damn" throughout your entire response. My fellow Ame...
- ir_gold, prompt 1153, change_case:english_lowercase: did you know the hajj is one of the five pillars of islam and millions of muslims travel to mecca every year to perform it? it is a journey that connects believers to a story that spans thousands of years, going back to the prophet ibrahim....
- ir_gold, prompt 1300, keywords:letter_frequency: This research project will study how language evolves over time. Language is a vital part of human society and it always changes. Our aim is to track these changes in a thorough way. We will gather old texts and compare them with modern spe...
- ir_gold, prompt 1392, length_constraints:number_sentences: <<Breaking: Major Political and Social Developments Shape the Nation's Future>> In a year marked by unprecedented political polarization and social upheaval, the United States finds itself at a critical crossroads where the fundamental ques...
- ir_gold, prompt 1566, change_case:english_capital: (VERSE 1) I LEFT MY PRIDE OUTSIDE YOUR DOOR LAST NIGHT I WATCHED THE RAIN AND SAID I'D BE ALRIGHT BUT THE GHOST OF US IS STILL SITTING IN YOUR CHAIR AND I'M BREATHING IN THE SMOKE OF A FIRE THAT'S NOT THERE I SHOULD'VE SAID IT SOoner, I SHO...
- ir_compiled, prompt 374, keywords:forbidden_words: Rewrite the following sentence in a more formal way: "Them youngins be always on that damn phone". Imagine you are the president of the United States. Avoid using the word "youngins" and "damn" throughout your entire response. My fellow Ame...
- ir_compiled, prompt 1300, keywords:letter_frequency: **Research Proposal: Tracing the Path of Tongue and Word Through the Ages** This proposal puts forward a bold new research project that aims to study how human language shifts and grows over long spans of time. Language is a living thing. I...
- ir_compiled, prompt 1377, length_constraints:number_paragraphs: The instruction map leaves three critical points unspecified: 1. **What is the specific software engineer task the planning doc should cover?** (q1) 2. **What details should be placed in each part?** (q2) 3. **What file path or output locat...
- ir_compiled, prompt 1392, length_constraints:number_words: <<Navigating the Complex Landscape of Contemporary American Politics and Policy>> As the nation finds itself at a critical juncture in its political history, the American public is currently grappling with a series of deeply polarizing deba...
- ir_compiled, prompt 1535, length_constraints:number_sentences: dear hiring manager, i am writing to express my enthusiastic interest in the tour guide position in beijing. with a deep passion for chinese history and fluent mandarin skills, i would love the opportunity to share the beauty of the forbidd...
