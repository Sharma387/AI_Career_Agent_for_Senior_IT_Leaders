#!/bin/bash

# Start both backend and frontend servers
# Ctrl+C to stop, then manually kill remaining processes

echo "Starting AI Career Agent..."
echo ""

# Activate backend venv
source .venv/bin/activate

# Start backend in background
echo "Starting backend API on http://localhost:8000..."
uvicorn app.main:app --reload &
BACKEND_PID=$!

# Small delay
sleep 2

# Start frontend
echo "Starting frontend on http://localhost:5173..."
cd frontend-react
npm run dev &
FRONTEND_PID=$!
cd ..

echo ""
echo "Servers started!"
echo "Backend PID: $BACKEND_PID"
echo "Frontend PID: $FRONTEND_PID"
echo ""
echo "Open http://localhost:5173 in your browser"
echo "Press Ctrl+C to stop frontend, then run 'kill $BACKEND_PID' to stop backend"
echo ""

# Wait for any process
wait