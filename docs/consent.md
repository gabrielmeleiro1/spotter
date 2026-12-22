# Recording consent

- What was recorded: 100 scripted workout-log audio clips recorded by 4 speakers with different accents (the 3 project group members plus 1 student volunteer) for speech-to-text and extraction evaluation.
- Consent & retention: All 4 speakers gave verbal consent to including these scripted clips in `data/recordings/` in the project repository so the evaluation results can be reproduced and verified. The scripted clips remain in the repository until course grading is complete; first names appear in recording folder and evaluation result filenames for reproducibility.
- Runtime app privacy: During normal use, audio is processed locally on the project computer (Whisper + Ollama) and is never sent to cloud services or saved after transcription. Confirmed workout logs stay in the local SQLite database (`data/spotter.db`) until deleted by the user.
