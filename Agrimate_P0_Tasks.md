# Agrimate GSD - P0 Tasks

Based on the Product Requirements Document (PRD) GSD breakdown, here is the organized checklist containing only the critical Phase 1 (P0) tasks across all modules.

## Phase 1 — Foundation & Infrastructure
- [ ] **T-001 Project Repo Setup**: Initialize monorepo with frontend, backend, ML folders. Setup CI/CD pipeline with GitHub Actions. *(S - 1d, DevOps)*
- [ ] **T-002 Database Schema Design**: Design PostgreSQL schema for users, farms, crops, sensors, orders, listings, transactions. *(M - 2d, Backend)*
- [ ] **T-003 Auth System**: JWT-based auth with OTP login (phone number). No email required for farmers. *(M - 2d, Backend)*
- [ ] **T-004 Farmer Profile Setup**: Form to capture: name, village, district, land size, crops grown, preferred language. *(S - 1d, Frontend)*
- [ ] **T-005 API Gateway Setup**: Setup rate limiting, auth middleware, logging, and error handling on all API routes. *(S - 1d, Backend)*
- [ ] **T-006 Multilingual i18n**: Implement i18n framework. Load language packs for Hindi, Tamil, Telugu, Punjabi, Marathi. *(M - 3d, Frontend)*
- [ ] **T-007 Voice Input Module**: Integrate Whisper STT. Record voice, transcribe, pass to Claude API, return voice response. *(L - 4d, AI/Voice)*

## Phase 2 — Soil & Crop Intelligence
- [ ] **T-009 Soil Report Upload**: QR scan + PDF/image upload for soil test reports. OCR to extract NPK, pH values automatically. *(M - 2d, Soil Module)*
- [ ] **T-010 Soil Health Score AI**: Claude API prompt to generate 0-100 soil score + deficiency list + corrective actions from soil data. *(M - 2d, AI)*
- [ ] **T-011 Crop Recommendation Engine**: Multi-factor AI engine: inputs soil data, weather API, water table, budget → outputs top 3 crops with scores. *(L - 5d, AI)*
- [ ] **T-012 Crop Comparison UI**: Side-by-side comparison card for 3 recommended crops: yield estimate, water need, market price, risk score. *(M - 2d, Frontend)*

## Phase 3 — IoT, Weather & Monitoring
- [ ] **T-016 IoT Sensor Onboarding**: UI to register sensors by type (moisture, temp, EC). Pair via QR code or manual device ID. *(M - 3d, IoT)*
- [ ] **T-017 MQTT Data Ingestion**: Setup MQTT broker. Receive sensor data every 5 mins. Store in TimescaleDB. *(L - 3d, IoT/Backend)*
- [ ] **T-018 Sensor Dashboard UI**: Real-time field map with colour-coded sensor zones. Charts for past 7 days per sensor. *(L - 4d, Frontend)*
- [ ] **T-019 Weather API Integration**: Integrate OpenWeatherMap + IMD API. Store hyper-local daily forecast per village coordinates. *(M - 2d, Backend)*
- [ ] **T-020 Weather Alert Engine**: Rule engine: frost < 4C → alert; rain > 40mm → alert; heat > 42C → alert. Push + SMS + Voice. *(M - 2d, Backend/Alerts)*
- [ ] **T-021 AUTO-ORDER FERTILISER LOGIC**: If soil sensor detects critical deficiency AND no pending order exists → auto-generate draft order → 1-tap approval. *(XL - 6d, AI/Orders)*
- [ ] **T-022 Emergency Supplier Escalation**: If local supplier cannot fulfil within 24hrs → auto-escalate to regional supplier. *(L - 4d, Orders/Backend)*

## Phase 4 — Market Intelligence & Sell Signal
- [ ] **T-026 Mandi Price Data Pipeline**: Scrape AGMARKNET + integrate private APIs. Update commodity prices every 2 hours per district. *(L - 4d, Data/Backend)*
- [ ] **T-027 Price History Database**: Store 3-year price history per commodity per district for trend analysis. *(M - 2d, Backend/DB)*
- [ ] **T-028 AI SELL SIGNAL Engine**: Claude analysis: current price vs historical mean + upcoming supply forecast → SELL NOW / HOLD / PROCESS. *(XL - 6d, AI)*
- [ ] **T-029 RAW vs. DRIED vs. VAP Calculator**: Revenue calculation as fresh, sun-dried, processed. Show profit delta. *(M - 3d, AI/Frontend)*

## Phase 5 — Digital Marketplace
- [ ] **T-033 Buyer Onboarding & Verification**: Buyer registration with GST/FSSAI verification. KYC document upload and admin review. *(L - 4d, Marketplace)*
- [ ] **T-034 Produce Listing UI**: Photo upload, quantity, grade, desired price, pickup location, available date. Published in <2 min. *(M - 3d, Frontend)*
- [ ] **T-035 AI Pricing Assistant**: Suggest optimal listing price based on current mandi rates, produce quality grade, and demand. *(M - 2d, AI)*
- [ ] **T-036 Buyer Search & Discovery**: Buyers search by crop, region, quantity, grade. Filters and map-based search. *(M - 3d, Frontend/Backend)*
- [ ] **T-037 Bidding System**: Buyers place bids on listings. Farmer sees all bids. Auto-expiry and accept/reject flow. *(L - 4d, Backend)*
- [ ] **T-038 Digital Contract Generation**: Auto-generate PDF contract on deal acceptance. Includes quantity, price, delivery date, quality terms. *(M - 3d, Backend/PDF)*
- [ ] **T-039 Payment Integration (UPI/Escrow)**: Integrate Razorpay. Buyer deposits to escrow on contract sign. Release to farmer on delivery confirmation. *(L - 5d, Payments)*

## Phase 6 — Logistics Integration
- [ ] **T-043 Uber Freight API Integration**: Connect Uber Freight / Porter API. Show available vehicles, estimated cost, and ETA. *(L - 5d, Logistics)*
- [ ] **T-044 Vehicle Size Calculator**: Input: crop type, quantity in kg → Auto-calculate minimum vehicle size required. *(S - 1d, Logistics/AI)*
- [ ] **T-045 1-Click Pickup Booking**: From confirmed sale: show vehicle options → farmer selects → booking confirmed → driver assigned. *(M - 3d, Frontend/Logistics)*
- [ ] **T-046 Shipment Live Tracking**: GPS tracking of vehicle shared with farmer and buyer. Real-time ETA updates. *(M - 2d, Frontend)*

## Phase 8 — Community & Support
- [ ] **T-058 Push Notification System**: Unified notification centre. Categories: Alerts, Market, Orders, Logistics, Community. Granular opt-in. *(M - 2d, Backend)*
