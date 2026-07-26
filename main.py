from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field
from neo4j import GraphDatabase
from typing import Optional
from datetime import datetime

app = FastAPI(title="Seatback Relax Library - Semantic Engine", version="2.2.0")

# Neo4j Database Connection Configuration 
# (Breeze.AI will parse these dependencies and driver configurations)
URI = "neo4j://localhost:7687"
AUTH = ("neo4j", "password")
driver = GraphDatabase.driver(URI, auth=AUTH)

# ==========================================
# DATA CONTRACTS (PYDANTIC MODELS)
# ==========================================

class BranchConfigRequest(BaseModel):
    manager_id: str
    branch_id: str
    max_capacity: int = Field(gt=0, description="Strictly greater than 0")

class IssueGuestPassRequest(BaseModel):
    librarian_id: str
    guest_name: str
    gov_id_ref: str

class TakeHomeLoanRequest(BaseModel):
    member_id: str
    isbn: str
    days: int = Field(json_schema_extra={'enum': [7, 15, 30, 45, 60]})

class GuestSlotRequest(BaseModel):
    temp_id: str = Field(description="1-Day Temporary Guest Pass ID")
    isbn: str
    desk_id: str
    slot_time: datetime

# ==========================================
# API ENDPOINTS & GRAPH MUTATIONS
# ==========================================

@app.post("/api/branch/configure")
async def configure_branch(req: BranchConfigRequest):
    """Branch Manager endpoint to configure branch capacity and catalog bounds in the graph."""
    cypher_query = """
    MERGE (bm:BranchManager {id: $manager_id})
    MERGE (l:LibraryBranch {id: $branch_id})
    MERGE (bm)-[:MANAGES]->(l)
    SET l.max_capacity = $max_capacity
    RETURN l.id AS branch_id, l.max_capacity AS max_capacity
    """
    try:
        with driver.session() as session:
            result = session.run(
                cypher_query, 
                manager_id=req.manager_id, 
                branch_id=req.branch_id, 
                max_capacity=req.max_capacity
            )
            record = result.single()
            if record:
                return {
                    "status": "success", 
                    "branch_id": record["branch_id"], 
                    "max_capacity": record["max_capacity"]
                }
            raise HTTPException(status_code=403, detail="Unauthorized Branch Manager ID or invalid branch identifier.")
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.post("/api/guest-pass")
async def issue_guest_pass(req: IssueGuestPassRequest):
    """Librarian endpoint to issue a 1-Day Temporary Guest Pass node."""
    temp_id = f"PASS-{int(datetime.now().timestamp())}"
    valid_date = datetime.now().isoformat()
    
    cypher_query = """
    MATCH (lib:Librarian {id: $librarian_id})
    MATCH (b:LibraryBranch)
    CREATE (g:Guest {id: $temp_id, name: $guest_name, gov_id: $gov_id_ref, valid_until: $valid_date})
    CREATE (b)-[:ISSUED_PASS]->(g)
    RETURN g.id AS temp_id
    """
    try:
        with driver.session() as session:
            result = session.run(
                cypher_query, 
                librarian_id=req.librarian_id, 
                temp_id=temp_id, 
                guest_name=req.guest_name, 
                gov_id_ref=req.gov_id_ref, 
                valid_date=valid_date
            )
            record = result.single()
            if record:
                return {"status": "success", "temp_id": record["temp_id"], "valid_date": valid_date}
            raise HTTPException(status_code=400, detail="Failed to issue guest pass. Verify Librarian credentials.")
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.post("/api/loan")
async def take_home_loan(req: TakeHomeLoanRequest):
    """Mode 1: Take-Home Loan execution (Members Only, strictly bounded durations)."""
    cypher_query = """
    MATCH (m:Member {id: $member_id})
    MATCH (b:Book {isbn: $isbn})
    WHERE b.status = 'AVAILABLE'
    SET b.status = 'ON_LOAN'
    CREATE (m)-[:ACTIVE_LOAN {days: $days, start_date: datetime()}]->(b)
    RETURN b.isbn AS isbn
    """
    try:
        with driver.session() as session:
            result = session.run(
                cypher_query, 
                member_id=req.member_id, 
                isbn=req.isbn, 
                days=req.days
            )
            record = result.single()
            if record:
                return {"status": "success", "message": f"Book {req.isbn} successfully loaned for {req.days} days."}
            raise HTTPException(status_code=400, detail="Loan denied. Book is unavailable or Member ID is invalid.")
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.post("/api/guest-slot")
async def book_guest_slot(req: GuestSlotRequest):
    """Mode 2: In-Library Reading Slot for Guest Visitors using a valid 1-Day Pass."""
    cypher_query = """
    MATCH (g:Guest {id: $temp_id})
    MATCH (b:Book {isbn: $isbn})
    WHERE b.status = 'AVAILABLE'
    MERGE (s:ReadingSlot {desk_id: $desk_id, time: $slot_time})
    SET b.status = 'IN_READING_ROOM'
    CREATE (g)-[:TEMPORARY_SLOT]->(s)-[:ASSIGNED_BOOK]->(b)
    RETURN s.desk_id AS desk
    """
    try:
        with driver.session() as session:
            result = session.run(
                cypher_query, 
                temp_id=req.temp_id, 
                isbn=req.isbn, 
                desk_id=req.desk_id, 
                slot_time=req.slot_time.isoformat()
            )
            record = result.single()
            if record:
                return {"status": "success", "message": f"Slot booked successfully at desk {req.desk_id}."}
            raise HTTPException(status_code=400, detail="Guest slot booking failed. Invalid/expired pass or book unavailable.")
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))