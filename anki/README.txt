Anki note types
---------------

Each note type's card templates and styling live in this directory, one
subdirectory per note type:

  connect-dots/   ConnectDots       (single card)
  hanzi/          Hanzi             (cards "Character from Hanzi" in traditional/,
                                     "Character from Simplified" in simplified/)
  local-media/    LocalMediaClips   (single card)
  tocfl/          TOCFL             (cards "meaning" and "listening")

A single-card note type keeps front-template.html, back-template.html and
styling.css directly in its directory. A note type with several cards keeps
styling.css in its directory, and each card's front-template.html and
back-template.html in a subdirectory named after the card (e.g. tocfl/meaning/),
or one the note type's scripts name explicitly (e.g. hanzi/traditional/).

  ./anki/<dir>/deploy.py   push the repository's templates and styling to Anki
                           (only what changed, showing a diff)
  ./anki/<dir>/backup.py   pull the templates and styling from Anki into the
                           repository, after editing them in Anki's own editor
                           (tocfl/ and hanzi/ only)

Both need Anki running with AnkiConnect. The shared code is in
utils/shared/anki_model_deploy.py.


ConnectDots design notes
---------
on mobile clicking anything flips the card to back side
---------
Click-to-Connect with unique right values support (many-to-one)
---------
we are going to populate files in @anki/connect-dots/ ignore other files in this project. Anki note will have a "Left" and "Right" field which will have a list of comma separated values.
Back card should show us if we did it correctly.
And front card will allow us to connect left items with right items, first element from "Left" field matches first element from the "Right" field, etc. UI should test users ability to connect left and right. But I am not sure what is the best looking and practical UI for this. It should work on mobile and desktop. Intersecting lines could get messy if we require dragging lines between left and right. Perhaps drag items from one list onto another list, and indicate that items were connected. Or perhaps a left column is fixed but right column should be rearranged to match items. Perhaps I would just need to click one item from one list and one item from second list and they would be considered connected.

Bonus points if we have a solution where elements of the right set are displayed only "unique" values, and then we don't know how many left elements are connected with each right element, but ideally UI should work to support this unique values display of right elements.

Propose ideas to implement this in anki cards.
